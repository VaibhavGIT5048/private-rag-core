// The live scenes of the landing page's feature story: small, real-looking Citely screens built from the Riverside Garden
// sample, the same figures as the hero, the GIFs and the journal. Each part animates in when its scene becomes the active
// one (.story-scene.is-active, styles/launch.css); without motion every part is simply there.
import React from "react";
import {Check, FolderOpen, MessageCircle, Highlighter, Calculator, Users, Building2, FileText, FileSpreadsheet, Presentation, Hash} from "lucide-react";

const at = d => ({'--d': d + 's'});
const Head = ({icon: Icon, title, tag}) => <div className="sc-head"><Icon size={18}/><b>{title}</b>{tag && <span>{tag}</span>}</div>;
const Chip = ({kind, children}) => {
  const Icon = kind === 'xls' ? FileSpreadsheet : kind === 'ppt' ? Presentation : FileText;
  return <span className={'sc-chip ' + kind}><Icon size={14}/>{children}</span>;
};
const Citely = ({d}) => <div className="sc-who a" style={at(d)}><span className="sc-tile">C</span>Citely</div>;

function Library() {
  const files = [['pdf', 'Garden proposal.pdf', '1.8 MB'], ['xls', 'Materials.xlsx', '126 KB'], ['ppt', 'Riverside.pptx', '2.6 MB']];
  return <>
    <Head icon={FolderOpen} title="Personal workspace" tag="Riverside"/>
    <ul className="sc-files">
      {files.map(([kind, name, size], i) => <li key={name} className="a" style={at(.15 + i * .35)}>
        <Chip kind={kind}>{kind.toUpperCase()}</Chip><span><b>{name}</b><small>{size}</small></span>
        <span className="sc-bar"><i style={at(.3 + i * .35)}/></span>
        <em className="sc-ready a" style={at(1.6 + i * .3)}><Check size={14}/>Ready</em>
      </li>)}
    </ul>
    <p className="sc-hint a" style={at(2.6)}>Ask across all three files, or pick one.</p>
  </>;
}

function Chat() {
  return <>
    <Head icon={MessageCircle} title="Document chat" tag="3 files"/>
    <p className="sc-ask sc-type" style={at(.2)}>How many rain barrels do we need?</p>
    <Citely d={1.3}/>
    <p className="sc-answer a" style={at(1.5)}>The garden needs <b>six rain barrels</b>. <Chip kind="pdf">Garden proposal.pdf · p. 3</Chip></p>
    <blockquote className="sc-source a" style={at(2.2)}><small>PAGE 3 · VOLUNTEER PLAN</small>“<mark style={at(2.6)}>Install six rain barrels</mark> by the shed.”</blockquote>
  </>;
}

function Notes() {
  return <>
    <Head icon={Highlighter} title="Garden proposal.pdf" tag="Page 3"/>
    <p className="sc-page">Volunteer plan. Each of the twelve volunteers will contribute <mark style={at(.4)}>four hours per month</mark> during the first season.</p>
    <div className="sc-note a" style={at(1.2)}>
      <small>MY NOTE <em className="sc-saved a" style={at(3)}><Check size={13}/>Saved</em></small>
      <p className="sc-type" style={at(1.5)}>Twelve volunteers × four hours = 48 hours a month.</p>
    </div>
  </>;
}

function Calculations() {
  const rows = [['Requested in total', '$2,050', 'ppt', 'Riverside.pptx · Slide 4'], ['Rain barrels (6)', '− $540', 'xls', 'Materials.xlsx · C9'], ['Signs', '− $310', 'xls', 'Materials.xlsx · C12']];
  return <>
    <Head icon={Calculator} title="Riverside budget" tag="Calculation"/>
    <p className="sc-ask sc-type" style={at(.2)}>What’s left for seeds after barrels and signs?</p>
    <Citely d={1.2}/>
    <div className="sc-rows">
      {rows.map(([label, value, kind, where], i) => <div key={label} className="sc-row a" style={at(1.4 + i * .3)}><span>{label}</span><b>{value}</b><Chip kind={kind}>{where}</Chip></div>)}
      <div className="sc-row total a" style={at(2.4)}><span>Left for seeds</span><b>$1,200</b><span className="sc-calc">2,050 − 540 − 310</span></div>
    </div>
  </>;
}

function Team() {
  return <>
    <Head icon={Users} title="riverside-team" tag="Team chat"/>
    <div className="sc-msg a" style={at(.2)}><span className="sc-av m">M</span><div><b>Maya</b><p><span className="sc-at">@Citely</span> how much can we spend on signs?</p></div></div>
    <div className="sc-msg a" style={at(1)}><span className="sc-av c">C</span><div><b>Citely</b><p>The proposal sets aside <b>$310</b>. <Chip kind="xls">Materials.xlsx · C12</Chip></p></div></div>
    <div className="sc-msg a" style={at(1.9)}><span className="sc-av a2">A</span><div><b>Ari</b><p>I’ll get a quote for the signs.</p></div></div>
    <div className="sc-typing a" style={at(2.6)}><Hash size={13}/>Maya is typing<i/><i/><i/></div>
  </>;
}

function Organizations() {
  return <>
    <Head icon={Building2} title="Riverside Garden" tag="Organization"/>
    <div className="sc-org">
      <div>
        <div className="sc-member"><span className="sc-av m">M</span><span>Maya<small>Owner</small></span></div>
        <div className="sc-member"><span className="sc-av a2">A</span><span>Ari<small>Editor</small></span></div>
        <div className="sc-member a" style={at(1.8)}><span className="sc-av s">S</span><span>Sam<small>Reader · invited</small></span></div>
        <div className="sc-invite"><span className="sc-type" style={at(.3)}>sam@riverside.org</span><b className="a" style={at(1.4)}>Invite</b></div>
      </div>
      <div className="sc-shared"><small>SHARED LIBRARY</small><Chip kind="pdf">Garden proposal.pdf</Chip><Chip kind="xls">Materials.xlsx</Chip><Chip kind="ppt">Riverside.pptx</Chip></div>
    </div>
    <p className="sc-toast a" style={at(2.4)}><Check size={14}/>Sam can read the shared library</p>
  </>;
}

export const scenes = {library: Library, citation: Chat, notes: Notes, calculations: Calculations, team: Team, organizations: Organizations};
