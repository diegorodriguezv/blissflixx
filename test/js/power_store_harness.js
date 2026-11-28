// Drives PowerStore through the sequences that matter. Run by
// test/test_power_store.py, skipped there when node is not installed.
//
// The store is now small on purpose. It says one line of text, and clears it
// when the page's own status poll starts answering again -- the same poll that
// decides when an error message stops being shown, which is why the text goes
// in that bar.

const fs = require('fs');
const path = require('path');

// The Python side of this is test/test_power_store.py, which skips when node
// is not installed. There is no JavaScript test runner in this project, so this
// is a plain node script that exits non-zero and prints what failed.
const REPO = path.resolve(__dirname, '..', '..');
const load = (p) => fs.readFileSync(path.join(REPO, p), 'utf8');

const failures = [];
function check(name, actual, expected) {
  const ok = JSON.stringify(actual) === JSON.stringify(expected);
  if (!ok) failures.push(name);
  console.log(`  ${ok ? 'ok  ' : 'FAIL'}  ${name}`);
  if (!ok) {
    console.log(`          expected: ${JSON.stringify(expected)}`);
    console.log(`          actual:   ${JSON.stringify(actual)}`);
  }
}

function makeWorld() {
  const world = {
    timers: new Map(),
    nextTimer: 1,
    errors: [],
    shown: [],
    calls: [],
  };

  // Modelled the way the real RiotControl behaves: on() walks the stores it
  // already holds. The first version of this harness recorded every listener
  // unconditionally and so passed a store that subscribed in its constructor
  // -- which, in index.html, is before the first addStore, so the real
  // RiotControl had attached the listener to nothing. The stub was kinder than
  // the thing it stood in for and hid the bug it was written to catch.
  world.stores = [];
  world.RiotControl = {
    on(event, fn) { world.stores.forEach((s) => s.on(event, fn)); },
    off(event, fn) { world.stores.forEach((s) => s.off(event, fn)); },
    trigger(event, arg) { world.stores.forEach((s) => s.trigger(event, arg)); },
    addStore(store) { world.stores.push(store); },
  };

  world.riot = {
    observable(self) {
      self._listeners = [];
      self.on = (e, fn) => { if (e !== '*') self._listeners.push([e, fn]); };
      self.off = (e, fn) => {
        self._listeners = self._listeners.filter(([n, f]) => n !== e || f !== fn);
      };
      self.trigger = (e, a) => self._listeners
        .filter(([n]) => n === e || n === '*')
        .forEach(([, fn]) => fn(a));
      return self;
    },
  };

  world.Utils = {
    rpc(module, fn, data, cb) {
      world.calls.push(`${module}.${fn}`);
      world.respond(cb);
    },
    isOffline: (err) => typeof err === 'string' && err.indexOf('/offline/') === 0,
    showError(err) { world.shown.push(err); },
  };

  world.window = {
    setTimeout(fn) { const id = world.nextTimer++; world.timers.set(id, fn); return id; },
    clearTimeout(id) { world.timers.delete(id); },
    // PlaybackStore starts a one-second poll. Never fired here -- the sequences
    // drive it through world.poll -- but the call has to exist.
    setInterval() { return 0; },
    clearInterval() {},
  };

  world.timerCount = () => world.timers.size;
  world.runTimers = () => {
    const pending = [...world.timers.values()];
    world.timers.clear();
    pending.forEach((fn) => fn());
  };

  const compile = (file, name) => new Function(
    'riot', 'RiotControl', 'Utils', 'window',
    load(file) + `\n;return ${name};`
  )(world.riot, world.RiotControl, world.Utils, world.window);

  const PlaybackStore = compile('html/js/PlaybackStore.js', 'PlaybackStore');
  const PowerStore = compile('html/js/PowerStore.js', 'PowerStore');

  // index.html's order: every store is built before the first addStore.
  world.playerStore = new PlaybackStore();
  world.store = new PowerStore(world.playerStore);
  world.RiotControl.addStore(world.playerStore);
  world.RiotControl.addStore(world.store);

  // One second of the page's status poll.
  world.poll = (err, status) => {
    if (err) {
      if (world.playerStore.online) {
        world.playerStore.online = false;
        world.playerStore.trigger('se_online_changed', false);
      }
      return;
    }
    if (!world.playerStore.online) {
      world.playerStore.online = true;
      world.playerStore.trigger('se_online_changed', true);
    }
    world.playerStore.status = status ||
      { State: 0, Msg: '', Title: '', Paused: false, Error: false };
    world.playerStore.trigger('se_status_changed');
  };

  // What the server sends while the machine is on its way down: the same bar an
  // error uses, and Restart so the close button stays out of the way. This is
  // the whole of how a tab that only watched finds out.
  world.announced = (msg) => ({
    State: 0, Msg: msg, Title: '', Paused: false, Error: true, Restart: true,
  });

  world.respond = (cb) => cb(null, null);
  return world;
}

console.log('PowerStore');

console.log('\n  the button was pressed');
{
  const w = makeWorld();
  w.store.power('reboot');
  check('says it is rebooting', w.store.getMsg(), 'Rebooting...');
  check('no error shown', w.shown, []);
  check('the server was asked', w.calls, ['server.reboot']);
}

console.log('\n  shutdown says something different');
{
  const w = makeWorld();
  w.store.power('shutdown');
  check('says it is shutting down', w.store.getMsg(), 'Shutting down...');
}

console.log('\n  the page is still answering, so nothing has happened yet');
{
  // While the server says the machine is going down, this stays up however many
  // times the page is asked. It used to be checked the other way round -- with a
  // status that said nothing about rebooting, expecting the text to stay -- which
  // is the rule this replaced: a status that does not mention a reboot is the
  // server saying it is not rebooting, and the server is what decides.
  const w = makeWorld();
  w.store.power('reboot');
  w.poll(null, w.announced('Rebooting...'));
  w.poll(null, w.announced('Rebooting...'));
  w.poll(null, w.announced('Rebooting...'));
  check('the message stays', w.store.getMsg(), 'Rebooting...');
}

console.log('\n  and the server saying no takes it down, tab pressed or not');
{
  const w = makeWorld();
  w.store.power('reboot');
  w.poll(null, w.announced('Rebooting...'));
  w.poll(null);   // a refusal: the flag is taken away again
  check('gone, because the machine is here and is not rebooting', w.store.getMsg(), null);
}

console.log('\n  the machine goes down and comes back');
{
  const w = makeWorld();
  w.store.power('reboot');
  w.poll('offline');
  check('still saying, while it is down', w.store.getMsg(), 'Rebooting...');
  w.poll(null);
  check('gone, the moment it answers again', w.store.getMsg(), null);
}

console.log('\n  a reboot that takes longer than a second or two');
{
  const w = makeWorld();
  w.store.power('reboot');
  w.poll('offline');
  for (let i = 0; i < 90; i++) w.poll('offline');   // a minute and a half
  check('still saying', w.store.getMsg(), 'Rebooting...');
  w.poll(null);
  check('and gone on the first answer back', w.store.getMsg(), null);
}

console.log('\n  shutdown: the machine does not come back');
{
  const w = makeWorld();
  w.store.power('shutdown');
  w.poll('offline');
  check('says it has shut down', w.store.getMsg(), 'Shutting down...');
  w.poll('offline');
  w.poll('offline');
  check('and stays, because nothing came back', w.store.getMsg(), 'Shutting down...');
}

console.log('\n  a real reboot, where this tab is never told the machine went away');
{
  // The sequences above all say the tab was told, with w.poll('offline'). On a
  // real reboot it usually is not: the machine's network goes down while there
  // are requests in flight, and a connection to a machine that has stopped
  // answering hangs rather than being refused. Nothing comes back with an
  // error, so nothing comes back at all until the machine is up again.
  //
  // Which left the tab that pressed the button saying "Rebooting..." for ever
  // after the machine was back -- while the tab beside it, which had only ever
  // had the server's answer, was already showing nothing.
  const w = makeWorld();
  w.store.power('reboot');
  w.poll(null, w.announced('Rebooting...'));   // the server says so
  for (let i = 0; i < 40; i++) { /* the machine is down and says nothing */ }
  w.poll(null);                                // and it is back
  check('gone, because the server now says it is not rebooting', w.store.getMsg(), null);
}

console.log('\n  and it still stays up while nothing can be heard either way');
{
  const w = makeWorld();
  w.store.power('shutdown');
  w.poll(null, w.announced('Shutting down...'));
  w.poll('offline');
  w.poll('offline');
  check('a shutdown still stays, because nothing came back', w.store.getMsg(), 'Shutting down...');
}

console.log('\n  the reply never arrives, because the machine went down first');
{
  const w = makeWorld();
  w.respond = (cb) => cb('/offline/offline');
  w.store.power('reboot');
  check('treated as the button working', w.store.getMsg(), 'Rebooting...');
  check('no error page', w.shown, []);
}

console.log('\n  the server said no');
{
  const w = makeWorld();
  w.respond = (cb) => cb('/parsererror%3A%20500/Could not reboot: ...');
  w.store.power('reboot');
  check('the message is taken down', w.store.getMsg(), null);
  check('and the error is shown', w.shown.length, 1);
}

console.log('\n  no timers at all');
{
  const w = makeWorld();
  w.store.power('reboot');
  w.poll('offline');
  w.poll(null);
  check('nothing was left armed', w.timerCount(), 0);
  w.store.power('shutdown');
  w.runTimers();
  check('and pressing again leaves nothing either', w.timerCount(), 0);
  check('the new message is up regardless', w.store.getMsg(), 'Shutting down...');
}

console.log('\n  a second press while one is pending');
{
  const w = makeWorld();
  w.store.power('reboot');
  w.store.power('shutdown');
  check('the later press is the one shown', w.store.getMsg(), 'Shutting down...');
  w.poll('offline');
  w.poll(null);
  check('and it clears on the way back', w.store.getMsg(), null);
}

// ---------------------------------------------------------------------------
// UpdateCheck: the page noticing the server changed underneath it.
//
// Written because this went wrong for three rounds. The browser was weeks
// behind, nothing in the page could tell, and the only available answer to
// "I changed it and nothing happened" was to change it again.
// ---------------------------------------------------------------------------

console.log('\n\nUpdateCheck');

function makeUpdateWorld() {
  const w = makeWorld();
  const UpdateCheck = new Function(
    'Utils', 'window',
    load('html/js/UpdateCheck.js') + '\n;return UpdateCheck;'
  )(w.Utils, w.window);
  w.check = new UpdateCheck(w.playerStore);
  return w;
}

console.log('\n  the server has not changed');
{
  const w = makeUpdateWorld();
  w.check.start();
  check('the build it loaded with was recorded', w.check.loaded, null);
}

console.log('\n  the server is still the same build');
{
  const w = makeUpdateWorld();
  let build = 'aaaaaaa';
  w.respond = (cb) => cb(null, build);
  w.check.start();
  check('recorded', w.check.loaded, 'aaaaaaa');
  build = 'aaaaaaa';
  w.check.poll();
  check('and no reload', w.check.reloading, false);
}

console.log('\n  the server has been updated underneath the page');
{
  const w = makeUpdateWorld();
  let build = 'aaaaaaa';
  let reloads = 0;
  w.window.location = { reload: () => { reloads++; } };
  w.respond = (cb) => cb(null, build);
  w.check.start();
  build = 'bbbbbbb';
  w.check.poll();
  check('the page reloads', reloads, 1);
  check('and does not queue another behind it', w.check.reloading, true);
  w.check.poll();
  check('still only one', reloads, 1);
}

console.log('\n  the server changed but something is playing');
{
  const w = makeUpdateWorld();
  let build = 'aaaaaaa';
  let reloads = 0;
  w.window.location = { reload: () => { reloads++; } };
  w.respond = (cb) => cb(null, build);
  w.check.start();
  build = 'bbbbbbb';
  w.playerStore.status = { State: 3 };
  w.check.poll();
  check('the page is left alone', reloads, 0);
  w.playerStore.status = { State: 0 };
  w.check.poll();
  check('and picks it up once nothing is playing', reloads, 1);
}

console.log('\n  the server cannot be asked');
{
  const w = makeUpdateWorld();
  w.respond = (cb) => cb('/offline/offline');
  let reloads = 0;
  w.window.location = { reload: () => { reloads++; } };
  w.check.start();
  w.check.poll();
  check('nothing is reloaded and nothing is recorded', [w.check.loaded, reloads], [null, 0]);
}

console.log('\n  a tick that arrives before the build this page loaded is known');
{
  const w = makeUpdateWorld();
  let reloads = 0;
  w.window.location = { reload: () => { reloads++; } };
  // start() never ran, so there is nothing to compare against, and the answer
  // is a perfectly good build. Comparing "bbbbbbb" with null finds a change
  // every time and reloads the page on its first tick, forever.
  w.respond = (cb) => cb(null, 'bbbbbbb');
  w.check.poll();
  check('no reload when there is nothing to compare against', reloads, 0);
}

console.log('');
if (failures.length) {
  console.log(`  ${failures.length} FAILED: ${failures.join(', ')}`);
  process.exit(1);
}
console.log('  all passed');
