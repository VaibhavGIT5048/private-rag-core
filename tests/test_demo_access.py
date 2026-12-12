"""Review-mode sign-up and demo delivery, with isolated DB and stubbed email."""
import os
import tempfile
import unittest
from pathlib import Path
from fastapi import HTTPException
from unittest.mock import patch, Mock
from fastapi.testclient import TestClient
from APP import db, auth
from APP.main import app, limiter

class DemoAccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dbpatch = patch.object(db, 'DB_PATH', Path(self.tmp.name) / 'test.db')
        self.dbpatch.start(); self.addCleanup(self.dbpatch.stop)
        env = patch.dict(os.environ, {'CITELY_APPROVED_EMAILS':'', 'CITELY_DEMO_RECIPIENT':'owner@example.com', 'ACS_SENDER_ADDRESS':'sender@example.com', 'JWT_SECRET_KEY':'test-only-secret-key-not-for-production'})
        env.start(); self.addCleanup(env.stop)
        dns = patch('APP.accounts.access_control._domain_receives_mail', return_value=True)   # no real DNS in tests
        dns.start(); self.addCleanup(dns.stop)
        db.init_db(); limiter.reset(); self.client = TestClient(app)
        self.payload = {'name':'Test Person','email':'visitor@example.com','phone':'+91 9876543210','comment':'Review research documents'}

    def test_direct_signup_creates_no_account_until_the_link_is_used(self):
        with patch('APP.main.otp_email.send_signup_link_email'):
            response = self.client.post('/auth/signup', json={'email':'visitor@example.com'})
        self.assertEqual(response.status_code, 201)
        self.assertIsNone(db.get_user_by_email('visitor@example.com'))

    def test_new_social_accounts_start_approved_and_nobody_is_asked_to_review(self):
        for n, provider in enumerate(['github','google']):
            email = f'visitor{n}@example.com'
            with self.subTest(provider=provider), patch(f'APP.main.auth.exchange_{provider}_code', return_value={'email':email,'provider_user_id':str(n)}), \
                 patch('APP.accounts.demo_access.notify_admin_of_pending_account') as told, patch('APP.main.notify_admin_of_pending_account') as told_main:
                response = self.client.post(f'/auth/{provider}/callback', json={'code':'test','redirect_uri':'http://localhost/callback'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['status'], 'approved')
                self.assertEqual(db.get_user_by_email(email)['status'], 'approved')
                self.assertEqual(told_main.call_count, 0)

    def test_existing_member_can_log_in(self):
        db.create_user('member@example.com', password_hash=auth.hash_password('TestPassword123'), email_verified=True)
        response = self.client.post('/auth/login', json={'email':'member@example.com','password':'TestPassword123'})
        self.assertEqual(response.status_code, 200)

    def test_existing_provider_identity_keeps_access_after_email_change(self):
        db.get_or_create_user_for_oauth('old@example.com','github','123')
        with patch('APP.main.auth.exchange_github_code', return_value={'email':'new@example.com','provider_user_id':'123'}):
            self.assertEqual(self.client.post('/auth/github/callback',json={'code':'test'}).status_code,200)

    def test_explicitly_approved_social_user_can_join(self):
        with patch.dict(os.environ, {'CITELY_APPROVED_EMAILS':'visitor@example.com'}), patch('APP.main.auth.exchange_google_code',return_value={'email':'visitor@example.com','provider_user_id':'123'}):
            self.assertEqual(self.client.post('/auth/google/callback',json={'code':'test','redirect_uri':'http://localhost/callback'}).status_code,200)

    def _file_request(self, **over):
        with patch('APP.main.deliver_demo_request'):
            response = self.client.post('/demo-requests', json={**self.payload, **over})
        self.assertEqual(response.status_code, 202)
        return response.json()

    def test_a_repeated_pending_request_does_not_tell_the_admin_again_or_look_different(self):
        with patch('APP.main.deliver_demo_request') as told:
            first = self.client.post('/demo-requests', json=self.payload)
            second = self.client.post('/demo-requests', json={**self.payload, 'email': 'Visitor@Example.com'})   # the same inbox
            other = self.client.post('/demo-requests', json={**self.payload, 'email': 'someone.else@example.com'})
        self.assertEqual((first.status_code, second.status_code, other.status_code), (202, 202, 202))
        self.assertEqual(set(first.json()), set(second.json()))                  # the answer does not reveal the repeat
        self.assertEqual(told.call_count, 2)                                      # told once for each inbox, not each press
        self.assertNotEqual(first.json()['check_token'], second.json()['check_token'])   # each requester still has a ticket of their own
        pending = [r['email'] for r in db.list_demo_requests('pending')]
        self.assertEqual(sorted(pending), ['someone.else@example.com', 'visitor@example.com'])   # the admin sees each inbox once

    def test_a_notice_that_failed_is_sent_again_by_the_next_try(self):
        with patch('APP.main.deliver_demo_request', side_effect=HTTPException(status_code=503, detail="down")):
            self.assertEqual(self.client.post('/demo-requests', json=self.payload).status_code, 503)
        with patch('APP.main.deliver_demo_request') as told:
            self.assertEqual(self.client.post('/demo-requests', json=self.payload).status_code, 202)
        self.assertEqual(told.call_count, 1)                                      # the admin was never told, so this one tells them

    def test_a_declined_address_gets_the_same_answer_as_any_other_and_is_told_nothing_extra(self):
        self._file_request()
        db.mark_demo_requests('visitor@example.com', 'declined')
        with patch('APP.main.deliver_demo_request') as told:
            again = self.client.post('/demo-requests', json=self.payload)
        self.assertEqual(again.status_code, 202)
        self.assertEqual(set(again.json()), {'detail', 'request_id', 'check_token'})
        self.assertEqual(told.call_count, 1)                                      # a new request after a decline is a new request

    def test_a_request_hands_back_a_private_token_and_stores_only_its_hash(self):
        body = self._file_request()
        self.assertTrue(body['request_id']); self.assertGreaterEqual(len(body['check_token']), 24)
        row = db.get_demo_request(body['request_id'])
        self.assertNotEqual(row['check_token_hash'], body['check_token'])   # never the token itself
        self.assertEqual(len(row['check_token_hash']), 64)

    def test_the_requester_can_check_status_and_sees_it_change_on_approval(self):
        body = self._file_request()
        url, headers = f"/demo-requests/{body['request_id']}/status", {'X-Check-Token': body['check_token']}
        self.assertEqual(self.client.get(url, headers=headers).json(), {'status': 'pending', 'decided_at': None})
        with patch('APP.accounts.demo_access.send_access_approved_email'):
            from APP.accounts.demo_access import approve_email
            approve_email('visitor@example.com')
        self.assertEqual(self.client.get(url, headers=headers).json()['status'], 'approved')

    def test_a_declined_request_reports_declined(self):
        body = self._file_request()
        db.mark_demo_requests('visitor@example.com', 'declined')
        got = self.client.get(f"/demo-requests/{body['request_id']}/status", headers={'X-Check-Token': body['check_token']}).json()
        self.assertEqual(got['status'], 'declined')
        self.assertEqual(got['decided_at'], db.get_demo_request(body['request_id'])['decided_at'])   # when it was decided: the page's "ask again after"
        self.assertTrue(got['decided_at'])

    def test_an_already_approved_address_is_approved_at_once(self):
        db.approve_access('visitor@example.com')
        body = self._file_request()
        self.assertEqual(self.client.get(f"/demo-requests/{body['request_id']}/status", headers={'X-Check-Token': body['check_token']}).json()['status'], 'approved')

    def test_the_browser_may_send_the_check_token_header(self):
        # The site calls this from another origin, so the server must allow the custom header
        # in its CORS preflight; without it the browser blocks the request before it is sent.
        r = self.client.options('/demo-requests/anything/status', headers={
            'Origin': 'http://localhost:3000', 'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'x-check-token'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn('x-check-token', r.headers['access-control-allow-headers'].lower())

    def test_the_browser_may_send_the_dev_key_header(self):
        # The dev API is locked behind X-Dev-Key (deploy/oracle/site-block.sh); the dev site sends it
        # from another origin, so the preflight must allow it.
        r = self.client.options('/documents', headers={
            'Origin': 'http://localhost:3000', 'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'x-dev-key,authorization'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn('x-dev-key', r.headers['access-control-allow-headers'].lower())

    def test_wrong_missing_and_unknown_look_identical(self):
        body = self._file_request()
        url = f"/demo-requests/{body['request_id']}/status"
        other = self._file_request(email='other@example.com')
        results = [self.client.get(url),                                                           # no token
                   self.client.get(url, headers={'X-Check-Token': 'wrong'}),                        # wrong token
                   self.client.get(url, headers={'X-Check-Token': other['check_token']}),           # another request's token
                   self.client.get('/demo-requests/does-not-exist/status', headers={'X-Check-Token': body['check_token']})]
        for r in results:
            self.assertEqual((r.status_code, r.json()['detail']), (404, 'Not found'))   # the body also carries the log id the app adds to every error

    def test_demo_delivery_never_creates_user(self):
        client = Mock(); client.begin_send.return_value.result.return_value = {'status':'Succeeded'}
        with patch('APP.accounts.demo_access.mail._get_client',return_value=client):
            response = self.client.post('/demo-requests',json=self.payload)
        self.assertEqual(response.status_code,202)
        message = client.begin_send.call_args.args[0]
        self.assertEqual(message['recipients']['to'],[{'address':'owner@example.com'}])
        self.assertIn('Review research documents',message['content']['plainText'])
        self.assertIsNone(db.get_user_by_email('visitor@example.com'))

    def test_invalid_or_missing_fields_do_not_send(self):
        with patch('APP.accounts.demo_access.mail._get_client') as client:
            for update in [{'name':' '},{'email':'not-an-email'},{'phone':'abcdefg'},{'comment':''},{'recipient':'attacker@example.com'}]:
                self.assertEqual(self.client.post('/demo-requests',json={**self.payload,**update}).status_code,422)
            client.assert_not_called()

    def test_failed_delivery_and_missing_config_are_not_success(self):
        with patch('APP.accounts.demo_access.mail._get_client',side_effect=RuntimeError('private secret')):
            response = self.client.post('/demo-requests',json=self.payload)
            self.assertEqual(response.status_code,503); self.assertNotIn('private secret', response.text)
        with patch.dict(os.environ, {'CITELY_DEMO_RECIPIENT':''}):
            self.assertEqual(self.client.post('/demo-requests',json=self.payload).status_code,503)

    def test_requests_are_rate_limited(self):
        with patch('APP.main.deliver_demo_request'):
            codes = [self.client.post('/demo-requests',json=self.payload).status_code for _ in range(4)]
            self.assertEqual(codes,[202,202,202,429])


class DesignedEmailTest(unittest.TestCase):
    def test_request_email_has_html_reply_to_and_escapes_visitor_text(self):
        from APP.auth import email_templates as t
        html = t.access_request_html(name='<b>Eve</b>', email='eve@example.org', phone='+1 555', reason='<script>x</script>', review_url='https://admin.citelyapp.tech/#prod/requests')
        self.assertNotIn('<script>x</script>', html)
        self.assertNotIn('<b>Eve</b>', html)
        self.assertIn('&lt;b&gt;Eve&lt;/b&gt;', html)
        for link in (t.INSTAGRAM_URL, t.X_URL, 'mailto:' + t.CONTACT_EMAIL):
            self.assertIn(link, html)
        self.assertEqual(t.X_URL, 'https://x.com/Citelyapp26')

    def test_every_email_has_a_plain_text_part_and_location(self):
        from APP.auth import email_templates as t
        for text in (t.signup_link_plaintext('https://x/l'), t.login_code_plaintext('123456'), t.reset_password_plaintext('https://x/r'), t.oauth_only_reset_plaintext(),
                     t.access_approved_plaintext(email='a@b.co'), t.access_request_plaintext(name='A', email='a@b.co', phone='1', reason='r', review_url=None)):
            self.assertIn('Dwarka, New Delhi', text)
            self.assertNotIn('MRIIRS', text)
