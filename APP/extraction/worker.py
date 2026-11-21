"""Single durable enrichment worker; no paid call without a ledger reservation, and none without the gateway's (feature
ocr_image, 0 points, the document's workspace): the extraction caps below stay as the platform's own limits.

Automatic SDK retries are disabled: ambiguous failures remain pending rather
than silently purchasing a second extraction. Deployment currently uses one
application process; do not start recovery concurrently in multiple replicas.
"""
from __future__ import annotations
import hashlib
import io
import json
import os
import threading
import time
from pathlib import Path
from APP import db
from APP.ai import gateway
from APP.extraction import store


def enabled(): return os.getenv('EVIDENCE_ENRICHMENT','false').lower() in ('true','1','yes')
def paid_enabled(): return os.getenv('EXTRACTION_PAID_ENABLED','false').lower() in ('true','1','yes')

class AzureExtractor:
    version='azure-di:2024-11-30:v1'
    def settings(self, mode):
        return {'version':self.version,'mode':mode,'model': 'prebuilt-read' if mode=='read' else 'prebuilt-layout'}
    def ready(self):
        return bool(os.getenv('AZURE_DOC_INTEL_ENDPOINT') and os.getenv('AZURE_DOC_INTEL_KEY'))
    def estimate(self, mode):
        return int(os.getenv('EXTRACTION_'+mode.upper()+'_MICROUSD_PER_PAGE','0'))
    def extract(self, data, mode):
        from azure.ai.documentintelligence import DocumentIntelligenceClient
        from azure.core.credentials import AzureKeyCredential
        client=DocumentIntelligenceClient(os.environ['AZURE_DOC_INTEL_ENDPOINT'],AzureKeyCredential(os.environ['AZURE_DOC_INTEL_KEY']),
            api_version='2024-11-30',retry_total=0,connection_timeout=15,read_timeout=90)
        try:
            args={'features':['formulas']} if mode=='formulas' else {}
            poller=client.begin_analyze_document('prebuilt-read' if mode=='read' else 'prebuilt-layout',
                body=data,content_type='application/octet-stream',**args)
            result=poller.result(timeout=180)
            text=result.content or ''
            formulas=[]
            for page in result.pages or []:
                for f in getattr(page,'formulas',None) or []:
                    formulas.append(f.value)
            for value in formulas: text=text.replace(':formula:',value,1)
            return {'text':text,'provenance':'ocr','content_type':'formula' if formulas else 'text',
                'extractor':self.version,'confidence':None if formulas else [w.confidence for p in result.pages or [] for w in p.words or []],
                'pages':len(result.pages or []) or 1,'formulas':formulas}
        finally: client.close()


def _expected_pages(data):
    """Pages known before the paid call: a PDF's own count, one for a picture."""
    if data[:5]==b'%PDF-':
        try:
            from pypdf import PdfReader
            return max(1,len(PdfReader(io.BytesIO(data)).pages))
        except Exception:
            return 1
    return 1


def process(job, provider=None):
    """Runs one claimed job to an end state, whatever fails on the way."""
    try:
        _process(job, provider)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).exception('Evidence job failed')
        store.finish(job, 'failed', f'Processing failed ({type(exc).__name__}). Retry to process it again.')


def _process(job, provider=None):
    provider=provider or AzureExtractor()
    owner,document=job['owner_id'],job['document_id']
    settings=provider.settings(job['mode'])
    key=hashlib.sha256(json.dumps([job['asset_hash'],settings],sort_keys=True).encode()).hexdigest()
    result=store.cached(owner,key)
    if result is None:
        if not provider.ready():
            store.finish(job,'blocked','Azure OCR credentials are not configured.'); return
        try:
            data=Path(job['asset_path']).read_bytes() # preflight before reserving/sending
            amount=provider.estimate(job['mode'])
            pages=_expected_pages(data)   # what is known before the call, so the reservation covers it
            charge=store.reserve(owner,document,key,amount*pages,int(os.getenv('EXTRACTION_UPLOAD_CAP_MICROUSD','0')),
                                 int(os.getenv('EXTRACTION_DAILY_CAP_MICROUSD','0')))
        except (ValueError,OSError) as exc:
            store.finish(job,'blocked',str(exc)); return
        # The gateway's entry for this request, billed to the document's workspace (not the creator's personal one).
        workspace=job.get('workspace_id') or owner
        failed=False
        try:
            with gateway.call(gateway.Context(workspace,owner,f'ocr:{charge}',0),'ocr_image',model=settings.get('model'),
                              units=pages,points=0) as call:
                # Marked paid, then pending, BEFORE dispatch. A process crash can never release a request that may
                # already have been billed.
                call.paid()
                store.charge_state(charge,'pending')
                try:
                    result=provider.extract(data,job['mode'])
                    store.cache(owner,document,key,result)
                    # Document Intelligence reports pages, not a final monetary bill. Compute from configured regional
                    # rates, retaining usage in cache. What the cap settles is never above what it reserved; the cost
                    # really billed is kept beside it in the ledger.
                    billed=amount*result.get('pages',1)
                    store.charge_state(charge,'reconciled',min(billed,amount*pages))
                    call.settle(micro_usd=billed,measured=True)
                except Exception:
                    failed=True       # sent, so its cost is uncertain: the gateway settles it at the reservation, never as free
        except gateway.Refused as refused:
            store.charge_state(charge,'released')   # nothing was sent
            store.finish(job,'blocked',f'Image processing is paused for this workspace: {refused}.'); return
        if failed:
            store.finish(job,'failed','The OCR request did not complete. Its charge is uncertain, so it is not retried by itself.'); return
    text=result.get('text','').strip()
    if text:
        store.add_record(job['region_id'],text,provenance=result.get('provenance','ocr'),
            content_type=result.get('content_type','text'),extractor=result.get('extractor',provider.version),
            settings=settings,confidence=result.get('confidence'))
    store.finish(job,'indexed_pending')


class Worker:
    def __init__(self,service):
        self.service=service; self.stop_event=threading.Event(); self.thread=None; self.retry_after={}
    def start(self):
        # Documents uploaded before evidence records existed join them, once,
        # in the background (nothing about their search or citations changes).
        threading.Thread(target=self.service.backfill_all_evidence, name='evidence-backfill', daemon=True).start()
        self.thread=threading.Thread(target=self.run,name='evidence-worker',daemon=True); self.thread.start()
    def stop(self):
        self.stop_event.set()
        if self.thread: self.thread.join(timeout=2)
    def run(self):
        with db.as_service():                  # a system worker over every owner's jobs
            self._loop()

    def _loop(self):
        import logging
        while not self.stop_event.wait(2):
            try:
                if not paid_enabled(): continue
                store.reconcile()
                store.settle_unresolved()
                job=store.claim()
                if job: process(job)
                for owner,document in store.documents_ready_to_publish():
                    if time.monotonic() < self.retry_after.get(document,0): continue
                    try:
                        self.service.publish_evidence(owner,document)
                        self.retry_after.pop(document,None)
                    except Exception:
                        # Stays indexed_pending and is retried, but not every
                        # 2 seconds: each attempt talks to Qdrant and the embedder.
                        self.retry_after[document]=time.monotonic()+60
                        logging.getLogger(__name__).exception('Publishing picture text failed; will retry in 60 s')
            except Exception:
                logging.getLogger(__name__).exception('Evidence worker deferred an update')
