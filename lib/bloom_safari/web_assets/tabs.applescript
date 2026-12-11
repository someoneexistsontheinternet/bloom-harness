-- Fixed slots in an exclusively owned pool window. Never attach to user windows.
on anchorURL(token)
    return "about:blank#bloom-pool-" & token
end anchorURL

on idleURL(token, slotNumber)
    return "about:blank#bloom-slot-" & token & "-" & slotNumber
end idleURL

on run argv
    set action to item 1 of argv
    if action is "status" then
        if application "Safari" is not running then return "stopped"
        tell application "Safari" to return "running:" & (count of windows)
    end if
    if action is "quit-if-empty" then
        if application "Safari" is not running then return "stopped"
        tell application "Safari"
            if (count of windows) is not 0 then return "preserved"
            quit
        end tell
        return "quit"
    end if
    if action is "open" then
        set token to item 2 of argv
        set slots to item 3 of argv as integer
        set anchor to my anchorURL(token)
        tell application "Safari"
            make new document with properties {URL:anchor}
            set w to front window
            set bounds of w to {50, 50, 562, 1000}
            set current tab of w to tab 1 of w
            return id of w as text
        end tell
    end if

    set windowID to item 2 of argv as integer
    set token to item 3 of argv
    set slots to item 4 of argv as integer
    set anchor to my anchorURL(token)
    tell application "Safari"
        set w to first window whose id is windowID
        if (URL of tab 1 of w) is not anchor then error "Tab pool anchor changed; leaving it untouched"
        if action is "init" then
            if (count of tabs of w) is not 1 then error "New pool window was modified"
            repeat with n from 1 to slots
                set targetURL to my idleURL(token, n)
                make new tab at end of tabs of w with properties {URL:targetURL}
            end repeat
            set current tab of w to tab 1 of w
            return "initialized"
        else if action is "close" then
            set present to (count of tabs of w) - 1
            if present > slots then error "Tab pool has unowned tabs; leaving it untouched"
            repeat with n from 1 to present
                set targetURL to my idleURL(token, n)
                if (URL of tab (n + 1) of w) is not targetURL then error "Tab pool still contains active or modified content; leaving it untouched"
            end repeat
            if (item 5 of argv) is "quit-if-last" and (count of windows) is 1 then
                quit
                return "quit"
            end if
            close w
            return "closed"
        end if
        if (count of tabs of w) is not (slots + 1) then error "Tab pool layout changed; leaving it untouched"
        if action is "resize" then
            set bounds of w to {50, 50, 50 + (item 5 of argv as integer), 50 + (item 6 of argv as integer)}
            return "resized"
        end if

        set slotNumber to item 5 of argv as integer
        set t to tab (slotNumber + 1) of w
        if action is "state" then
            set nativeURL to URL of t
            set stateText to do JavaScript "JSON.stringify({url:location.href,ready:document.readyState,stamp:window.__bloom41Lease||''})" in t
            return nativeURL & linefeed & stateText
        else if action is "navigate" then
            if (URL of t) is not (item 6 of argv) then error "Idle tab changed; leaving it untouched"
            set URL of t to item 7 of argv
            return "navigating"
        else if action is "claim" then
            if (URL of t) is not (item 6 of argv) then error "Tab navigated before ownership was recorded"
            if (do JavaScript "location.href" in t) is not (item 6 of argv) then error "Tab document has not committed"
            set leaseToken to item 7 of argv
            do JavaScript ("if(window.__bloom41Lease && window.__bloom41Lease !== '" & leaseToken & "') throw new Error('Tab lease changed'); Object.defineProperty(window,'__bloom41Lease',{value:'" & leaseToken & "',configurable:false}); 'claimed';") in t
            return "claimed"
        end if

        set leaseToken to item 6 of argv
        set stamp to do JavaScript "window.__bloom41Lease||''" in t
        if stamp is not "" and stamp is not leaseToken then error "Tab lease changed; leaving it untouched"
        if action is "reset" then
            set actualURL to URL of t
            if stamp is not leaseToken and actualURL is not (item 7 of argv) and actualURL is not (item 8 of argv) then error "Tab URL changed; leaving it untouched"
            set targetURL to my idleURL(token, slotNumber)
            set URL of t to targetURL
            return "reset"
        end if
        if stamp is not leaseToken then error "Tab document changed; leaving it untouched"
        if action is "select" then
            set current tab of w to t
            return "selected"
        else if action is "eval" then
            if (item 8 of argv) is "selected" and (index of current tab of w) is not (slotNumber + 1) then error "Capture tab selection changed"
            set js to read POSIX file (item 7 of argv) as «class utf8»
            return do JavaScript ("if(window.__bloom41Lease !== '" & leaseToken & "') throw new Error('Tab lease changed');" & linefeed & js) in t
        end if
        error "Unknown tab bridge action"
    end tell
end run
