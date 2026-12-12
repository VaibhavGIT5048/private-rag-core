// The live scenes of the landing page's feature story: small, real-looking Citely screens built from the Riverside Garden
// sample (the same figures as the hero, the GIFs and the journal). Chat, highlights, calculations and team chat sit beside
// the document they cite, as in the product. Each part animates in when its scene becomes the active one
// (.story-scene.is-active, styles/launch.css); without motion every part is simply there.
import React from "react";
import {Check, MousePointer2} from "lucide-react";
import {LibraryIcon, ChatIcon, NotesIcon, CalculationIcon, TeamIcon, OrganizationIcon, UploadIcon, PdfIcon, WordIcon, SheetIcon, SlidesIcon, PersonIcon, VerifiedIcon} from "./icons";

const at = d => ({'--d': d + 's'});
const kinds = {pdf: PdfIcon, doc: WordIcon, xls: SheetIcon, ppt: SlidesIcon};
const Chip = ({kind, children, d}) => { const Icon = kinds[kind];
  return <span className={'sc-chip ' + kind + (d !== undefined ? ' a' : '')} style={d !== undefined ? at(d) : undefined}><Icon size={14}/>{children}</span>; };
const Citely = ({d}) => <div className="sc-who a" style={at(d)}><span className="sc-tile">C</span>Citely</div>;
const Doc = ({kind, name, where, children}) => <div className="sc-doc"><div className="sc-doc-bar"><Chip kind={kind}>{name}</Chip><span>{where}</span></div><div className="sc-page">{children}</div></div>;
const Lines = ({n, from = 0}) => Array.from({length: n}, (_, i) => <i key={i} className="sc-line" style={{width: [92, 84, 96, 70, 88, 78][(i + from) % 6] + '%'}}/>);
const Cursor = ({d}) => <span className="sc-cursor" style={at(d)} aria-hidden="true"><MousePointer2 size={16}/></span>;

function Library() {
  const files = [['pdf', 'Garden proposal.pdf', '1.8 MB'], ['xls', 'Materials.xlsx', '126 KB'], ['ppt', 'Riverside.pptx', '2.6 MB']];
  return <div className="sc-lib">
    <div className="sc-spaces" role="presentation">
      <span className="is-on"><LibraryIcon size={16}/>Personal library</span>
      <span><PersonIcon size={16}/>Personal workspace</span>
      <span><OrganizationIcon size={16}/>Organization workspace</span>
    </div>
    <div className="sc-drop">
      <span className="sc-drop-icon"><UploadIcon size={26}/></span>
      <b>Drop files to upload</b><small>PDF, Word, Excel and PowerPoint</small>
      {files.map(([kind, name], i) => <span key={name} className="sc-fly" style={{...at(.2 + i * .3), '--x': (i - 1) * 70 + 'px'}}><Chip kind={kind}>{name}</Chip></span>)}
    </div>
    <ul className="sc-files">
      {files.map(([kind, name, size], i) => <li key={name} className="a" style={at(1.2 + i * .25)}>
        <Chip kind={kind}>{kind.toUpperCase()}</Chip><span><b>{name}</b><small>{size}</small></span>
        <span className="sc-bar"><i style={at(1.3 + i * .25)}/></span>
        <em className="sc-ready a" style={at(2.4 + i * .2)}><Check size={14}/>Ready</em>
      </li>)}
    </ul>
  </div>;
}

function Chat() {
  return <div className="sc-app">
    <div className="sc-side">
      <div className="sc-head"><ChatIcon size={17}/><b>Document chat</b><span>3 files</span></div>
      <p className="sc-ask sc-type" style={at(.2)}>How many rain barrels do we need?</p>
      <Citely d={1}/>
      <p className="sc-answer a" style={at(1.15)}>The garden needs <b>six rain barrels</b>. <span className="sc-cite-btn">1</span></p>
      <Chip kind="pdf" d={1.4}>Garden proposal.pdf · p. 3</Chip>
      <Cursor d={1.6}/>
    </div>
    <Doc kind="pdf" name="Garden proposal.pdf" where="Page 3 of 8">
      <small className="sc-kicker">VOLUNTEER PLAN</small>
      <Lines n={3}/>
      <p className="sc-quote">Install <mark className="sc-target" style={at(2.3)}>six rain barrels</mark> by the shed.</p>
      <Lines n={3} from={2}/>
    </Doc>
  </div>;
}

function Notes() {
  return <div className="sc-app wide-doc">
    <Doc kind="pdf" name="Garden proposal.pdf" where="Page 3 of 8">
      <div className="sc-tools a" style={at(.9)}><i className="y"/><i className="g"/><i className="p"/><NotesIcon size={15}/>Add note</div>
      <small className="sc-kicker">VOLUNTEER PLAN</small>
      <p className="sc-quote">Each of the twelve volunteers will contribute <mark style={at(.4)}>four hours per month</mark> during the first season.</p>
      <Lines n={4}/>
    </Doc>
    <div className="sc-side">
      <div className="sc-head"><NotesIcon size={17}/><b>Notes</b></div>
      <div className="sc-note a" style={at(1.3)}>
        <small>“four hours per month” · p. 3</small>
        <p className="sc-type" style={at(1.6)}>Twelve volunteers × four hours = 48 hours a month.</p>
        <em className="sc-saved a" style={at(2.8)}><Check size={13}/>Saved</em>
      </div>
    </div>
  </div>;
}

function Calculations() {
  const rows = [['Requested in total', '$2,050'], ['Rain barrels (6)', '− $540'], ['Signs', '− $310']];
  return <div className="sc-app">
    <div className="sc-side">
      <div className="sc-head"><CalculationIcon size={17}/><b>Riverside budget</b></div>
      <p className="sc-ask sc-type" style={at(.2)}>What’s left for seeds after barrels and signs?</p>
      <Citely d={1}/>
      <div className="sc-rows">
        {rows.map(([label, value], i) => <div key={label} className="sc-row a" style={at(1.2 + i * .3)}><span>{label}</span><b>{value}</b><span className="sc-ref">{i + 1}</span></div>)}
        <div className="sc-row total a" style={at(2.2)}><span>Left for seeds</span><b>$1,200</b></div>
      </div>
    </div>
    <Doc kind="ppt" name="Riverside.pptx" where="Slide 4">
      <small className="sc-kicker">RIVERSIDE GARDEN</small>
      <b className="sc-slide-title">Project budget</b>
      <dl className="sc-table">
        {[['Seeds', '$1,200'], ['Rain barrels', '$540'], ['Signs', '$310']].map(([k, v], i) => <React.Fragment key={k}><dt>{k}</dt><dd className={i ? 'sc-hit' : ''} style={at(1.3 + i * .3)}>{v}</dd></React.Fragment>)}
        <dt>Total</dt><dd className="sc-hit" style={at(1.2)}>$2,050</dd>
      </dl>
    </Doc>
  </div>;
}

function Team() {
  const cells = [['A', 'Item', 'Cost'], ['10', 'Seeds', '$1,200'], ['11', 'Rain barrels', '$540'], ['12', 'Signs', '$310'], ['13', 'Total', '$2,050']];
  return <div className="sc-app">
    <div className="sc-side">
      <div className="sc-head"><TeamIcon size={17}/><b>riverside-team</b><span>Team chat</span></div>
      <div className="sc-msg a" style={at(.2)}><span className="sc-av m">M</span><div><b>Maya</b><p><span className="sc-at">@Citely</span> how much can we spend on signs?</p></div></div>
      <div className="sc-msg a" style={at(1)}><span className="sc-av c">C</span><div><b>Citely</b><p>The proposal sets aside <b>$310</b>.</p><Chip kind="xls">Materials.xlsx · C12</Chip></div></div>
      <div className="sc-msg a" style={at(2.2)}><span className="sc-av a2">A</span><div><b>Ari</b><p>I’ll get a quote for the signs.</p></div></div>
    </div>
    <Doc kind="xls" name="Materials.xlsx" where="Sheet 1 · C12">
      <table className="sc-sheet"><tbody>
        {cells.map(([row, b, c], i) => <tr key={row}><th>{i ? row : ''}</th><td>{b}</td><td className={row === '12' ? 'sc-cell' : ''} style={row === '12' ? at(1.4) : undefined}>{c}</td></tr>)}
      </tbody></table>
    </Doc>
  </div>;
}

function Organizations() {
  return <div className="sc-org">
    <div className="sc-members">
      <div className="sc-head"><OrganizationIcon size={17}/><b>Riverside Garden</b><span>Organization</span></div>
      <div className="sc-member"><span className="sc-av m">M</span><span>Maya<small>Owner</small></span></div>
      <div className="sc-member"><span className="sc-av a2">A</span><span>Ari<small>Editor</small></span></div>
      <div className="sc-member a" style={at(1.8)}><span className="sc-av s">S</span><span>Sam<small>Reader · invited</small></span></div>
      <div className="sc-invite"><span className="sc-type" style={at(.3)}>sam@riverside.org</span><b className="a" style={at(1.4)}>Invite</b></div>
    </div>
    <div className="sc-shared"><small>SHARED LIBRARY</small><Chip kind="pdf">Garden proposal.pdf</Chip><Chip kind="xls">Materials.xlsx</Chip><Chip kind="ppt">Riverside.pptx</Chip></div>
    <p className="sc-toast a" style={at(2.4)}><Check size={14}/>Sam can read the shared library</p>
  </div>;
}

// Fact-checking against a Word file: the claim, the verdict, and the paragraph that settles it.
function FactCheck() {
  return <div className="sc-app">
    <div className="sc-side">
      <div className="sc-head"><VerifiedIcon size={17}/><b>Fact check</b><span>Volunteer guide</span></div>
      <p className="sc-ask sc-type" style={at(.2)}>Do volunteers meet every Saturday?</p>
      <Citely d={1}/>
      <p className="sc-answer a" style={at(1.15)}><b>Not every one.</b> They meet on Saturdays from 9 to 12, except in August. <span className="sc-cite-btn">1</span></p>
      <Chip kind="doc" d={1.4}>Volunteer guide.docx · ¶ 4</Chip>
    </div>
    <Doc kind="doc" name="Volunteer guide.docx" where="Paragraph 4">
      <small className="sc-kicker">SCHEDULE</small>
      <Lines n={2}/>
      <p className="sc-quote">Volunteers meet on <mark className="sc-target" style={at(2.1)}>Saturdays from 9 to 12, except in August</mark>, when the garden rests.</p>
      <Lines n={3} from={1}/>
    </Doc>
  </div>;
}

export const scenes = {library: Library, citation: Chat, notes: Notes, calculations: Calculations, team: Team, organizations: Organizations, factcheck: FactCheck};
