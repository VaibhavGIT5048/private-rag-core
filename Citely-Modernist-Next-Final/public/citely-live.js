/* The organization desk's live channel (contract: docs/Story B contract.txt, "LIVE CHANNEL").
   The connection is ONE declared machine. Owner: this module (the server owns every durable fact; nothing here is written over the socket).
   States:  idle (not on a desk) | connecting (ticket, socket, hello, catching up) | live | reconnecting (waiting to retry) | offline (no network, or retries used up) | stopped (the server said no)
   Moves:   step(state, event) is the ONLY function that changes the state. Events: open, hello, close{code}, timer, net{online}, retry, leave.
            A move the table does not list returns the same state unchanged.
   Exit:    connecting ends by hello, a close, or its timer (CONNECT_MS: a ticket, socket or hello that never comes counts as one failed try, #69);
            reconnecting ends by its timer; offline ends by the browser's online event or the person's Retry; stopped ends by the person's Retry.
   Retry:   a retry is a new ticket (single use) and a new socket; messages are never resent from here (the HTTP post carries its own client_message_id). */
(function (root) {
  const BACKOFF_MS = [1000, 2000, 4000, 8000, 15000, 30000];
  const CONNECT_MS = 15000;     // #69 the longest a connect (ticket, socket, hello, catch-up) may take before it counts as a failed try
  const MAX_TRIES = 8;          // after this many failed tries the machine ends offline, with a Retry
  const STOP = {4403: 'not_allowed', 4410: 'closed', 4413: 'too_large', 4409: 'replaced'};

  const initial = () => ({name: 'idle', tries: 0, delay: 0, reason: '', code: 0});
  const make = (s, patch) => ({...s, ...patch});

  // What a close means. 4409 never reconnects by itself: two tabs would replace each other forever.
  function afterClose(s, code) {
    if (STOP[code]) return make(s, {name: 'stopped', reason: STOP[code], code, delay: 0});
    const tries = s.tries + 1;
    if (code === 4401 && tries >= 3) return make(s, {name: 'stopped', reason: 'auth', code, tries, delay: 0});
    if (tries > MAX_TRIES) return make(s, {name: 'offline', reason: 'gave_up', code, tries, delay: 0});
    const wait = BACKOFF_MS[Math.min(tries - 1, BACKOFF_MS.length - 1)];
    const delay = code === 4401 ? 300 : code === 4429 ? Math.max(15000, wait * 2) : wait;
    return make(s, {name: 'reconnecting', reason: '', code, tries, delay});
  }

  const TABLE = {
    idle: {open: s => make(s, {name: 'connecting', tries: 0, delay: 0, reason: '', code: 0})},
    connecting: {hello: s => make(s, {name: 'live', tries: 0, delay: 0, reason: '', code: 0}), close: (s, e) => afterClose(s, e.code), timer: s => afterClose(s, 4408), net: (s, e) => e.online ? s : make(s, {name: 'offline', reason: 'no_network', delay: 0}), leave: () => initial()},
    live: {close: (s, e) => afterClose(s, e.code), net: (s, e) => e.online ? s : make(s, {name: 'offline', reason: 'no_network', delay: 0}), leave: () => initial()},
    reconnecting: {timer: s => make(s, {name: 'connecting', delay: 0}), net: (s, e) => e.online ? s : make(s, {name: 'offline', reason: 'no_network', delay: 0}), leave: () => initial()},
    offline: {net: (s, e) => e.online ? make(s, {name: 'connecting', tries: 0, delay: 0, reason: '', code: 0}) : s, retry: s => make(s, {name: 'connecting', tries: 0, delay: 0, reason: '', code: 0}), leave: () => initial()},
    stopped: {retry: s => make(s, {name: 'connecting', tries: 0, delay: 0, reason: '', code: 0}), leave: () => initial()},
  };
  const EVENTS = new Set(['open', 'hello', 'close', 'timer', 'net', 'retry', 'leave']);

  function step(state, event) {
    if (!event || !EVENTS.has(event.t)) throw new Error('Unknown live event');
    const move = TABLE[state.name]?.[event.t];
    return move ? move(state, event) : state;
  }

  // History (over HTTP) and live frames meet here: by id, a later copy wins, in server order. Nothing is doubled, nothing dropped.
  function mergeMessages(list, extra) {
    const byId = new Map();
    for (const m of [...list, ...extra]) byId.set(m.id, m);
    return [...byId.values()].sort((a, b) => (a.seq ?? Infinity) - (b.seq ?? Infinity));
  }

  // Everything that arrives (a socket frame, a history page) is checked before the page uses it: a malformed or hostile frame is dropped,
  // it never throws and never reaches the screen. Text is never trusted as HTML either (the page renders it as text).
  const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  const str = v => typeof v === 'string';
  const int = v => Number.isInteger(v) && v >= 0;
  const idName = u => isObj(u) && str(u.id) && (u.name === undefined || u.name === null || str(u.name));
  const quoteOk = q => q === null || q === undefined || (isObj(q) && str(q.id) && str(q.excerpt) && str(q.author_name) && (q.kind === 'user' || q.kind === 'citely'));
  const messageOk = m => isObj(m) && str(m.id) && Number.isFinite(m.seq) && str(m.body) && (m.kind === 'user' || m.kind === 'citely') && (m.author_id === null || m.author_id === undefined || str(m.author_id)) && quoteOk(m.quoted);
  const highlightOk = h => isObj(h) && str(h.id) && int(h.page_number) && str(h.quote) && int(h.page_char_start) && int(h.page_char_end) && h.page_char_end > h.page_char_start;
  const noteOk = n => isObj(n) && str(n.id) && int(n.revision) && str(n.content) && (n.author_id === null || n.author_id === undefined || str(n.author_id));
  function frameOk(f) {
    if (!isObj(f) || !str(f.t)) return false;
    switch (f.t) {
      case 'ping': return true;
      case 'hello': return (f.members === undefined || (Array.isArray(f.members) && f.members.every(idName))) && (f.presence === undefined || (Array.isArray(f.presence) && f.presence.every(p => isObj(p) && str(p.id))));
      case 'members': return Array.isArray(f.members) && f.members.every(idName);
      case 'message': return messageOk(f.message);
      case 'highlight': return highlightOk(f.highlight);
      case 'highlight_deleted': case 'note_deleted': return str(f.id);
      case 'note': return noteOk(f.note);
      case 'presence': return Array.isArray(f.users) && f.users.every(idName);
      case 'reactions': return str(f.message_id) && Array.isArray(f.reactions) && f.reactions.every(r => isObj(r) && str(r.emoji) && str(r.user_id));   // #72
      case 'typing': return idName(f.user);
      case 'role': return ['owner', 'editor', 'reader'].includes(f.role);
      default: return false;
    }
  }

  /* The client: the impure shell around step(). options:
       url            wss address of /ws/orgs
       ticket()       -> Promise<string> (a new single-use ticket)
       catchUp(after) -> Promise<{messages:[], head}>  all chat after a cursor over HTTP (pages joined by the caller)
       on: {state(s), hello(h), message(m), reactions(frame), highlight(h), highlight_deleted(id), note(n), note_deleted(id), presence(users), typing(u), history(messages)}
       Frames that arrive while catching up are held and released in order after the merge, so a message committed between the HTTP read and
       the subscription is not lost. */
  function client(options) {
    const on = options.on || {};
    let state = initial(), socket = null, timer = null, generation = 0, cursor = 0, held = null, lastTyping = 0;
    const emit = prev => { if (state.name !== prev.name || state.tries !== prev.tries || state.reason !== prev.reason) on.state?.(state); };
    function teardown() { generation++; clearTimeout(timer); timer = null; held = null; const s = socket; socket = null; if (s) { s.onclose = s.onmessage = s.onerror = null; try { s.close(); } catch {} } }
    function send(event) {
      const prev = state;
      state = step(state, event);
      emit(prev);
      if (state.name === prev.name) return;
      if (state.name === 'connecting') { clearTimeout(timer); timer = setTimeout(() => send({t: 'timer'}), CONNECT_MS); connect(); }
      else if (state.name === 'live') { clearTimeout(timer); timer = null; }
      else if (state.name === 'reconnecting') { teardown(); timer = setTimeout(() => send({t: 'timer'}), state.delay); }
      else if (state.name !== 'live') teardown();   // live keeps its socket; offline, stopped and idle close it
    }
    function deliver(frame) {
      switch (frame.t) {
        case 'message': cursor = Math.max(cursor, frame.message?.seq || 0); on.message?.(frame.message); break;
        case 'highlight': on.highlight?.(frame.highlight); break;
        case 'highlight_deleted': on.highlight_deleted?.(frame.id); break;
        case 'note': on.note?.(frame.note); break;
        case 'note_deleted': on.note_deleted?.(frame.id); break;
        case 'members': on.members?.(frame.members); break;
        case 'presence': on.presence?.(frame.users); break;
        case 'typing': on.typing?.(frame); break;
        case 'reactions': on.reactions?.(frame); break;
        case 'role': on.role?.(frame.role); break;
        default: break;
      }
    }
    const safeDeliver = frame => { try { deliver(frame); } catch { /* a callback of the page threw: this frame is lost, the channel goes on */ } };
    async function connect() {
      const mine = ++generation;
      let ticket;
      try { ticket = await options.ticket(); } catch (error) {
        if (mine !== generation) return;
        const status = error?.status;
        send({t: 'close', code: status === 401 ? 4401 : status === 403 || status === 404 ? 4403 : 1013});
        return;
      }
      if (mine !== generation) return;
      const ws = new WebSocket(options.url);
      socket = ws;
      ws.onopen = () => ws.send(JSON.stringify({t: 'auth', ticket}));
      ws.onclose = event => { if (mine === generation) send({t: 'close', code: event.code}); };
      ws.onmessage = async event => {
        if (mine !== generation) return;
        let frame; try { frame = JSON.parse(event.data); } catch { return; }
        if (!frameOk(frame)) return;
        if (frame.t === 'ping') { try { ws.send('{"t":"pong"}'); } catch {} return; }
        if (frame.t === 'hello') {
          held = [];
          try { on.hello?.(frame); } catch { /* a page callback threw: the channel goes on (#69) */ }
          try {
            const caught = await options.catchUp(cursor);
            if (mine !== generation) return;
            for (const m of caught.messages || []) cursor = Math.max(cursor, m.seq || 0);
            on.history?.(caught.messages || []);
          } catch { if (mine === generation) { ws.close(); send({t: 'close', code: 1013}); } return; }
          const queue = held; held = null;
          for (const f of queue) safeDeliver(f);
          send({t: 'hello'});
          return;
        }
        if (held) held.push(frame); else safeDeliver(frame);
      };
    }
    return {
      open() { send({t: 'open'}); },
      retry() { send({t: 'retry'}); },
      leave() { send({t: 'leave'}); },
      net(online) { send({t: 'net', online}); },
      typing() { const t = Date.now(); if (state.name !== 'live' || !socket || t - lastTyping < 2000) return; lastTyping = t; try { socket.send('{"t":"typing"}'); } catch {} },
      state: () => state,
      setCursor(seq) { cursor = Math.max(cursor, seq || 0); },
    };
  }

  root.CitelyLive = {step, initial, mergeMessages, client, frameOk, messageOk, highlightOk, noteOk, BACKOFF_MS, MAX_TRIES, CONNECT_MS};
})(typeof window !== 'undefined' ? window : globalThis);
