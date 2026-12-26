// Kaden's windows on KDE Wayland, where a window cannot keep itself above others or choose
// where it opens: KWin does both for them. Loaded once a session by Kaden
// (kaden.frontends.kwin). It keeps a Kaden window above the rest while its title ends in
// " (on top)" (the mascot's "Kaden mascot", Air's box "Kaden"), follows the title as the
// user turns that on and off, and puts the mascot back where the user last left it when
// it opens again, while the session lasts. A window is followed once its title says on
// top (the mascot's: from the start), so another window titled "Kaden" (the desktop
// app's) is left as the user has it.

const MASCOT = "Kaden mascot";
const BOX = "Kaden";
const ON_TOP = " (on top)";
let leftAt = null;  // where the user last dropped the mascot, this session

function isMascot(window) {
    return window.caption === MASCOT || window.caption === MASCOT + ON_TOP;
}

function follow(window) {
    if (window.kadenFollowed
            || !(isMascot(window) || window.caption === BOX + ON_TOP)) {
        return;
    }
    window.kadenFollowed = true;
    window.keepAbove = window.caption.endsWith(ON_TOP);
    if (isMascot(window)) {
        if (leftAt !== null) {
            const g = window.frameGeometry;
            window.frameGeometry = {x: leftAt.x, y: leftAt.y, width: g.width, height: g.height};
        }
        window.interactiveMoveResizeFinished.connect(function () {
            leftAt = {x: window.frameGeometry.x, y: window.frameGeometry.y};
        });
    }
    window.captionChanged.connect(function () {
        window.keepAbove = window.caption.endsWith(ON_TOP);
    });
}

workspace.windowList().forEach(function (window) {
    follow(window);
    window.captionChanged.connect(function () { follow(window); });
});
workspace.windowAdded.connect(function (window) {
    follow(window);
    // A title set just after the window opened, or turned to on top later.
    window.captionChanged.connect(function () { follow(window); });
});
