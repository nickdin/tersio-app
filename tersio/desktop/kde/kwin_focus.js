// Report which window has focus, once, and then sit still.
//
// KWin is the only thing on this desktop that knows which window is focused.
// It exposes no D-Bus method that says so — `org.kde.KWin.queryWindowInfo`
// asks the *user* to click a window — but it will run a script of ours inside
// itself, and inside it `workspace.activeWindow` is simply there.  So this is
// the question asked from the only place it can be answered from, and the
// answer is handed back over D-Bus to the Tersio process that loaded it.
//
// Tersio loads this, reads the one report, and unloads it again (about 9 ms
// for the round trip, measured 2026-08-19).  It deliberately does not stay
// loaded watching `workspace.windowActivated`: a script left behind in KWin
// outlives the Tersio that loaded it and would spend the rest of the session
// calling a D-Bus name nobody answers.  Leftover desktop state is exactly what
// cost Phase 1 a silently dead hotkey.
//
// The uuid is what Tersio compares; the class and caption are for the log, so
// a human reading `empirics.jsonl` can tell which window a dictation went to
// without decoding a uuid.  A null active window — no window focused at all,
// which happens for a moment during any switch — reports empty fields, and
// Tersio reads that as "unknown" rather than as "a different window".

var w = workspace.activeWindow;
callDBus(
    "org.tersio.FocusGuard",
    "/org/tersio/FocusGuard",
    "org.tersio.FocusGuard",
    "Report",
    w ? String(w.internalId) : "",
    w ? String(w.resourceClass) : "",
    w ? String(w.caption) : ""
);
