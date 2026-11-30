// Kaden's desktop mascot on KDE Wayland, where a window cannot keep itself above others or
// choose where it opens: KWin does both for it. Loaded once a session by Kaden
// (kaden.frontends.desktop.kwin). It keeps the window titled "Kaden mascot (on top)" above
// the rest, follows the title as the user turns that on and off, and puts the mascot back
// where the user last left it when it opens again, while the session lasts.

const TITLE = "Kaden mascot";
const ON_TOP = " (on top)";
let leftAt = null;  // where the user last dropped it, this session

function isMascot(window) {
    return window.caption === TITLE || window.caption === TITLE + ON_TOP;
}

function follow(window) {
    if (!isMascot(window) || window.kadenFollowed) {
        return;
    }
    window.kadenFollowed = true;
    window.keepAbove = window.caption === TITLE + ON_TOP;
    if (leftAt !== null) {
        const g = window.frameGeometry;
        window.frameGeometry = {x: leftAt.x, y: leftAt.y, width: g.width, height: g.height};
    }
    window.captionChanged.connect(function () {
        window.keepAbove = window.caption === TITLE + ON_TOP;
    });
    window.interactiveMoveResizeFinished.connect(function () {
        leftAt = {x: window.frameGeometry.x, y: window.frameGeometry.y};
    });
}

workspace.windowList().forEach(follow);
workspace.windowAdded.connect(function (window) {
    follow(window);
    // A title set just after the window opened.
    window.captionChanged.connect(function () { follow(window); });
});
