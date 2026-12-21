// Bring one window to the front, once, and then sit still (GitHub issue #710).
//
// The window is not in this file: a KWin script takes no arguments, and
// writing a copy of it per window would leave files behind.  So the script asks
// the Tersio that loaded it which window it wants, by calling the method
// `Target` on the D-Bus name kwin_focus.js reports to (it answers with the
// window's id), finds that window among KWin's own, makes it the
// active one, and tells Tersio what it did.  Tersio unloads it afterwards, as it
// does kwin_focus.js: a script left in KWin outlives the Tersio that loaded it.
//
// Setting `workspace.activeWindow` is KWin's own way to activate a window, and
// it switches to the window's virtual desktop when the window is on another.
// "activated" says KWin took the request, not that focus has arrived: Tersio
// waits for the focus reading to say that.  "gone" says no window by that id is
// open any more.

var busName = "org.tersio.FocusGuard";

callDBus(busName, "/org/tersio/FocusGuard", "org.tersio.FocusGuard", "Target", function (uuid) {
    var found = null;
    var windows = workspace.windowList();
    for (var i = 0; i < windows.length; i++) {
        if (String(windows[i].internalId) === String(uuid)) {
            found = windows[i];
            break;
        }
    }
    if (found) {
        workspace.activeWindow = found;
    }
    callDBus(busName, "/org/tersio/FocusGuard", "org.tersio.FocusGuard", "Activated",
             found ? "activated" : "gone");
});
