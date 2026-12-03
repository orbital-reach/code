#!/bin/bash
# The Archer (the ROS router) on the OptiPlex's own Ethernet port, eno1, for
# a while, and back again.
#
# Normally eno1 is the panel Pi's direct cable (profile panel-direct) and the
# OptiPlex reaches the Archer by a USB adapter ("Wired connection 1"):
# docs/control-panel.md, "The panel's cable". With the adapter away and the
# Archer's cable in eno1, `on` gives eno1 the adapter's two addresses, by a
# profile kept in memory only: a reboot forgets it, and panel-direct comes
# back by itself.
#
# Until then it outranks panel-direct (autoconnect priority 20 against 10),
# so a cable pulled and put back, or the router restarting, brings it back.
# It did not at first: on 2026-12-03 eno1's link dropped for 1.5 min,
# NetworkManager put panel-direct on it when the link came back, and the
# station opened with no way to the router. So the panel Pi's cable goes
# back in eno1 only after `off` (or a reboot).
#
#   scripts/archer_on_eno1.sh on       # the Archer on eno1, now
#   scripts/archer_on_eno1.sh off      # back to the panel Pi's profile
#   scripts/archer_on_eno1.sh status   # what eno1 has, and who answers
#
# No sudo: NetworkManager lets the desktop's own user do this.

IFACE=eno1
TEMP=archer-temp
PANEL=panel-direct
PANEL_PI=192.168.0.73
ADAPTER_PROFILE="Wired connection 1"
TEMP_PRIORITY=20   # panel-direct's is 10
HOSTS=(192.168.0.1 192.168.0.246 192.168.50.2)
NAMES=("router" "camera Pi" "arm's Jetson")

active_on_iface() {
    nmcli -g GENERAL.CONNECTION device show "$IFACE" 2>/dev/null
}

has_link() {
    [ "$(cat "/sys/class/net/$IFACE/carrier" 2>/dev/null)" = 1 ]
}

answers() {
    ping -c2 -i0.2 -W1 -q "$1" >/dev/null 2>&1
}

cmd_status() {
    local link=DOWN profile i dev reply
    has_link && link=up
    profile=$(active_on_iface)
    echo "$IFACE: link $link, profile ${profile:-none}"
    ip -br -4 addr show "$IFACE"
    for i in "${!HOSTS[@]}"; do
        dev=$(ip route get "${HOSTS[$i]}" 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -1)
        reply="no answer"
        answers "${HOSTS[$i]}" && reply=answers
        printf '  %-14s %-14s via %-16s %s\n' "${HOSTS[$i]}" "${NAMES[$i]}" "${dev:-no route}" "$reply"
    done
}

# Back by itself after a link drop, ahead of panel-direct. --temporary keeps
# the change in memory, as the profile is. A profile made by the first
# version of this script (autoconnect no) gets it from the next `on`.
keep_coming_back() {
    nmcli connection modify --temporary "$TEMP" \
        connection.autoconnect yes connection.autoconnect-priority "$TEMP_PRIORITY"
}

cmd_on() {
    if [ "$(active_on_iface)" = "$TEMP" ]; then
        keep_coming_back || exit 1
        echo "$TEMP is already up on $IFACE."
        cmd_status
        return 0
    fi
    if [ "$(nmcli -g GENERAL.STATE connection show "$ADAPTER_PROFILE" 2>/dev/null)" = activated ]; then
        echo "The USB adapter's profile ($ADAPTER_PROFILE) is up: the Archer is reached that way already." >&2
        echo "Unplug the adapter first, or two ports would both claim 192.168.0.220. Nothing changed." >&2
        exit 1
    fi
    if ! has_link; then
        echo "$IFACE has no link: is the router's cable in the OptiPlex's own Ethernet port? Nothing changed." >&2
        exit 1
    fi
    if [ "$(active_on_iface)" = "$PANEL" ] && answers "$PANEL_PI"; then
        echo "The panel Pi ($PANEL_PI) answers on $IFACE: its cable is in, not the router's. Nothing changed." >&2
        exit 1
    fi
    if nmcli connection show "$TEMP" >/dev/null 2>&1; then
        keep_coming_back || exit 1
    else
        nmcli connection add save no type ethernet ifname "$IFACE" con-name "$TEMP" \
            connection.autoconnect yes connection.autoconnect-priority "$TEMP_PRIORITY" \
            ipv4.method manual ipv4.addresses "192.168.0.220/24,192.168.50.220/24" \
            ipv4.never-default yes ipv4.ignore-auto-dns yes \
            ipv6.method auto ipv6.never-default yes ipv6.ignore-auto-dns yes || exit 1
    fi
    nmcli connection up "$TEMP" || exit 1
    cmd_status
    echo
    echo "Until a reboot, or '$0 off'. If the station was open, close and reopen it to use this port."
}

cmd_off() {
    if nmcli connection show "$TEMP" >/dev/null 2>&1; then
        nmcli connection delete "$TEMP" || exit 1
    else
        echo "$TEMP is not there (already off, or the OptiPlex has rebooted since)."
    fi
    if [ "$(active_on_iface)" != "$PANEL" ]; then
        nmcli connection up "$PANEL" \
            || echo "$PANEL did not come up now; it comes up by itself once the panel Pi's cable is in $IFACE." >&2
    fi
    cmd_status
}

case "${1:-}" in
    on) cmd_on ;;
    off) cmd_off ;;
    status) cmd_status ;;
    *)
        echo "usage: $0 on|off|status" >&2
        exit 2
        ;;
esac
