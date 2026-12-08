#!/usr/bin/env python3
"""
Set up a replacement camera computer (a Raspberry Pi 4) for the station, and check it.

Run it on the STATION COMPUTER. Three ways:

    ~/arm_ws/scripts/new_camera_pi_setup.py --stick   what a new card needs, onto a USB stick
    ~/arm_ws/scripts/new_camera_pi_setup.py           find the camera computer, set it up, check it
    ~/arm_ws/scripts/new_camera_pi_setup.py --check   check the camera computer; change nothing
    ~/arm_ws/scripts/new_camera_pi_setup.py --address 192.168.0.57    skip the search

The teachers' manual has the step by step ("Camera Computer Replacement");
the engineering notes are docs/camera-pi-runbook.md section 9.

TWO CASES, one program:

- THE OLD CARD IN A NEW PI: the board died and its card did not. The card
  holds everything, but the new board has a new network card (MAC), and the
  router's reservation for 192.168.0.246 names the old one's
  (camera-pipeline.md s9), so the router hands it some other address. It
  is found by a search, and given 192.168.0.246 as its own (D-086).
- A NEW CARD, prepared somewhere with internet by camera_pi_prepare.sh from
  a stick this program made (--stick). The exhibit has no internet, and
  Ubuntu's updates, ROS 2 and the build need it. Such a card comes up at
  192.168.0.246 with this computer's key already on it.

WHAT THE CAMERA COMPUTER NEEDS. Each is checked first and done only when
missing, so it is safe to run again:

1. The user `orbitalreach`, which the station logs in as
   (power/switches.py CAMERA_PI_USER), with this computer's SSH key in its
   ~/.ssh/authorized_keys. Every station program reaches it with BatchMode.
2. That user in the video group (camera-pi-runbook.md s0 and s5).
3. `sudo -n /usr/sbin/shutdown -h now` allowed, and nothing else, by
   /etc/sudoers.d/arm-camera-power (remote-power.md s14): RESTART CAMERAS,
   SHUT DOWN and Power Switches halt it before cutting its plug.
4. ~/.config/arm_station/ros.env with this computer's ROS_DOMAIN_ID and
   ARM_DDS_PROFILE, and fastdds.xml naming 192.168.0.246 (camera-pipeline.md
   s9). A board set up as the second camera Pi (ARM_CAMERA_HOST=pi3, D-077)
   becomes the first.
5. A text-only start, multi-user.target (runbook s0: the desktop cost the
   cameras CPU and the board its power headroom).
6. The camera service, arm-cameras, installed and enabled; its unit comes
   from the Pi's own run_cameras.sh --print-service.
7. The fixed address 192.168.0.246/24 on its wired port, as a NetworkManager
   profile, `arm-lan` (D-086). The station, Power Switches, RESTART CAMERAS
   and pi_wake.sh all name that address.

On the station computer it changes one thing: 192.168.0.246 loses the old
card's SSH host key and gets the new one's, read over a login made with this
computer's own key. Without that, the station's ssh refuses the new card.

WHAT IT ONLY CHECKS: that the board is a Raspberry Pi 4 (the camera list's
socket paths are a Pi 4's), Ubuntu 24.04, ROS 2 and the built workspace;
each camera cameras.yaml gives the first camera Pi, in its socket; each
one's pictures reaching this computer (camera_info, as the station judges a
camera); and the board's power (vcgencmd's under-voltage bits).

WHAT IT CANNOT DO: anything that needs the internet. A card without ROS is
sent back to camera_pi_prepare.sh.

STATUS (2026-12-07): written on the dev laptop and tested there against a
fake camera computer (src/arm_station/test/test_new_camera_pi_setup.py).
NOT YET RUN against a real one. The first run should be `--check` on the
camera computer there now: it changes nothing, and every line should be OK
except, on the old card, the fixed address, which it has from the router.
"""

import argparse
import concurrent.futures
import datetime
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
# The arm's set-up program came first; its general machinery (the terminal,
# ssh with a password once, sudo, the address helpers) is used from there.
import new_arm_setup as common  # noqa: E402

REPO = HERE.parent
CAMERAS_YAML = REPO / 'src' / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'
PREPARE_SCRIPT = HERE / 'camera_pi_prepare.sh'
STATION_ENV = HERE / 'station_env.sh'

PI_USER = 'orbitalreach'
DEFAULT_PI_HOST = '192.168.0.246'
PI_PREFIX = 24
# The camera computer's `host` in cameras.yaml (cameras.launch.py HOST_PI).
HOST_IN_YAML = 'pi'
PROFILE_NAME = 'arm-lan'
SERVICE = 'arm-cameras'
UNIT_PATH = '/etc/systemd/system/arm-cameras.service'
SUDOERS_FILE = '/etc/sudoers.d/arm-camera-power'
# Word for word as remote-power.md s14 has it, and as camera_pi_power.py and
# power/switches.py run it (CAMERA_PI_SHUTDOWN).
SUDOERS_LINE = '%s ALL=(root) NOPASSWD: /usr/sbin/shutdown -h now\n' % PI_USER
DDS_SETTING = '~/.config/arm_station/fastdds.xml'
# Raspberry Pi Ltd's MAC prefixes. The first camera Pi's was d8:3a:dd, the
# second's dc:a6:32 (camera-pi-runbook.md s8, camera-pipeline.md s9).
RASPBERRY_OUIS = ('b8:27:eb', 'dc:a6:32', 'e4:5f:01', 'd8:3a:dd', '28:cd:c1',
                  '2c:cf:67', '88:a2:9e')
# The control panel's Pi: a Raspberry Pi too, on its own cable to eno1
# (docs/control-panel.md s11). Never the camera computer.
PANEL_PI_HOST = '192.168.0.73'
STICK_FOLDER = 'arm-setup'
# The settings ros.env carries on the old card (camera-pi-runbook.md s0, "The
# picture size"). They apply only to a camera without its own size in
# cameras.yaml; the four corners have theirs.
PICTURE_SIZE = (('ARM_CAMERA_WIDTH', '1600'), ('ARM_CAMERA_HEIGHT', '1200'))

# Seconds. The second camera Pi answered ssh 116 s after a reboot
# (runbook s8, step 7), the only start timed, so the messages say three
# minutes; a camera's watchdog gives it 45 s to publish.
WAIT_ADDRESS_S = 90
WAIT_DOWN_S = 60
WAIT_UP_S = 240
WAIT_PICTURES_S = 90

STEPS = ('check this computer', 'find the camera computer', 'log in to it',
         'set it up', 'restart it', 'check it')


# --- the scripts that run on the camera computer -----------------------------

# Read only. One key=value per line.
FACTS = r"""
main() {
kv() { printf '%s=%s\n' "$1" "$2"; }
kv user "$(id -un)"
kv groups "$(id -nG)"
kv hostname "$(hostname)"
kv os "$(lsb_release -ds 2>/dev/null || echo unknown)"
kv codename "$(lsb_release -cs 2>/dev/null)"
kv arch "$(uname -m)"
kv model "$(tr -d '\0' < /proc/device-tree/model 2>/dev/null)"
if [ -f /opt/ros/jazzy/setup.bash ]; then kv ros yes; else kv ros no; fi
ws="$HOME/arm_ws"
if [ -f "$ws/install/setup.bash" ]; then kv built yes; else kv built no; fi
if [ -x "$ws/scripts/run_cameras.sh" ]; then kv run_cameras yes; else kv run_cameras no; fi
kv commit "$(git -C "$ws" rev-parse --short=7 HEAD 2>/dev/null)"
if sudo -n true 2>/dev/null; then kv sudo_all yes; else kv sudo_all no; fi
if sudo -n -l /usr/sbin/shutdown -h now >/dev/null 2>&1; then kv sudo_shutdown yes
else kv sudo_shutdown no; fi
env_file="$HOME/.config/arm_station/ros.env"
if [ -f "$env_file" ]; then
  while IFS= read -r line || [ -n "$line" ]; do kv rosenv "$line"; done < "$env_file"
fi
dds="$HOME/.config/arm_station/fastdds.xml"
if [ -f "$dds" ]; then
  sed -n 's:.*<address>\([^<]*\)</address>.*:ddsaddr=\1:p' "$dds"
fi
kv target "$(systemctl get-default 2>/dev/null)"
kv service_enabled "$(systemctl is-enabled @SERVICE@ 2>/dev/null)"
kv service_active "$(systemctl is-active @SERVICE@ 2>/dev/null)"
ip -o -4 addr show | awk '{print "addr=" $2 " " $4}'
for d in /sys/class/net/*; do
  n=${d##*/}
  [ "$n" = lo ] && continue
  kv mac "$n $(cat "$d/address" 2>/dev/null)"
done
if command -v nmcli >/dev/null 2>&1; then
  kv nmcli yes
  nmcli -t -f UUID,TYPE,DEVICE connection show 2>/dev/null |
  while IFS=: read -r uuid type dev; do
    [ "$type" = 802-3-ethernet ] || continue
    name=$(nmcli -g connection.id connection show "$uuid" 2>/dev/null)
    method=$(nmcli -g ipv4.method connection show "$uuid" 2>/dev/null)
    addrs=$(nmcli -g ipv4.addresses connection show "$uuid" 2>/dev/null)
    ifname=$(nmcli -g connection.interface-name connection show "$uuid" 2>/dev/null)
    kv profile "$uuid|$name|$method|$addrs|$ifname|$dev"
  done
else
  kv nmcli no
fi
for f in /dev/v4l/by-path/*; do [ -e "$f" ] && kv v4lpath "${f##*/} $(readlink -f "$f")"; done
for f in /dev/v4l/by-id/*; do [ -e "$f" ] && kv v4lid "${f##*/} $(readlink -f "$f")"; done
for f in /etc/ssh/ssh_host_*_key.pub; do [ -r "$f" ] && kv hostkey "$(cut -d' ' -f1,2 "$f")"; done
kv throttled "$(vcgencmd get_throttled 2>/dev/null | cut -d= -f2)"
for d in /sys/class/hwmon/hwmon*; do
  if [ "$(cat "$d/name" 2>/dev/null)" = rpi_volt ]; then
    kv volt_alarm "$(cat "$d/in0_lcrit_alarm" 2>/dev/null)"
  fi
done
klog=$(journalctl -b -k -q --no-pager 2>/dev/null)
if [ -n "$klog" ]; then
  kv undervoltage_logged "$(printf '%s\n' "$klog" | grep -ci undervoltage)"
fi
kv uptime "$(cut -d' ' -f1 /proc/uptime)"
}
main < /dev/null
""".replace('@SERVICE@', SERVICE)

# The camera computer's ros.env and fastdds.xml, written by the user it runs
# as: no sudo. Each file is written by rename, and a profile that already
# names the address is kept as it is: the old card's is the one measured.
USER_SETTINGS = r"""
import os
import re

DOMAIN = @DOMAIN@
ADDRESS = @ADDRESS@
PROFILE_XML = @PROFILE@
SETTING = @SETTING@
folder = os.path.join(os.path.expanduser('~'), '.config', 'arm_station')
os.makedirs(folder, exist_ok=True)


def read(path):
    try:
        with open(path, encoding='utf-8') as handle:
            return handle.read()
    except OSError:
        return None


def write(path, text):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as handle:
        handle.write(text)
    if os.path.exists(path):
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
    os.replace(tmp, path)


profile = os.path.join(folder, 'fastdds.xml')
old = read(profile)
if old is None or re.findall(r'<address>([^<]*)</address>', old) != [ADDRESS]:
    if old is not None:
        write(profile + '.before-setup', old)
    write(profile, PROFILE_XML)
    print('CHANGED fastdds.xml')
env = os.path.join(folder, 'ros.env')
old = read(env)
lines = old.splitlines() if old else []
want = {'ROS_DOMAIN_ID': str(DOMAIN), 'ARM_DDS_PROFILE': SETTING}
out, seen, changed = [], set(), set()
for line in lines:
    key, sep, value = line.partition('=')
    key = key.strip() if sep and not line.lstrip().startswith('#') else None
    if key in want:
        if key in seen:
            changed.add(key)
            continue
        seen.add(key)
        if value != want[key]:
            changed.add(key)
            line = '%s=%s' % (key, want[key])
    elif key == 'ARM_CAMERA_HOST' and value.strip() not in ('', 'pi'):
        changed.add(key)
        continue
    out.append(line)
for key in want:
    if key not in seen:
        out.append('%s=%s' % (key, want[key]))
        changed.add(key)
if changed:
    if old is not None:
        write(env + '.before-setup', old)
    write(env, '\n'.join(out) + '\n')
    print('CHANGED ros.env ' + ','.join(sorted(changed)))
print('SETTINGS DONE')
"""

# The unit, printed by the Pi's own run_cameras.sh into a file the user owns,
# so root installs it from a path: sudo -S already reads the password from
# stdin, and nothing else may.
PRINT_UNIT = ('f=$(mktemp) && "$HOME/arm_ws/scripts/run_cameras.sh" --print-service > "$f" '
              '&& grep -q "^ExecStart=" "$f" && echo "UNIT $f"')

# This computer's side of the picture check: a listener on the station's own
# ROS graph (station_env.sh), for each camera's camera_info, which is what
# the station judges a camera by (cameras.yaml, "LIVENESS").
PICTURE_CHECK = r"""
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo

limit = float(sys.argv[1])
ids = sys.argv[2:]
rclpy.init()
node = Node('new_camera_pi_setup_check')
seen = set()
for cid in ids:
    node.create_subscription(CameraInfo, '/cameras/%s/camera_info' % cid,
                             lambda msg, cid=cid: seen.add(cid), qos_profile_sensor_data)
end = time.monotonic() + limit
while time.monotonic() < end and len(seen) < len(ids):
    rclpy.spin_once(node, timeout_sec=0.25)
for cid in ids:
    print('picture %s %s' % (cid, 'yes' if cid in seen else 'no'))
node.destroy_node()
rclpy.try_shutdown()
"""


# --- pure helpers (the tests call these directly) ---------------------------

def looks_like_pi(mac):
    """Return the reason this network card looks like a Raspberry Pi's, or ''."""
    if mac and mac.lower()[:8] in RASPBERRY_OUIS:
        return 'a Raspberry Pi'
    return ''


def dds_profile(address):
    """
    Return the camera computer's Fast DDS profile: ROS on its wired address only.

    The form camera-pipeline.md s9 describes (UDPv4, the address in
    interfaceWhiteList, the built-in transports off), each <address> on a line
    of its own, as station_env.sh and run_cameras.sh read it with sed.
    """
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            "<!-- The camera computer's ROS traffic on its wired address only\n"
            '     (docs/camera-pipeline.md section 9). Written by\n'
            '     scripts/new_camera_pi_setup.py; station_env.sh applies it only\n'
            '     while the address is up. -->\n'
            '<profiles xmlns="http://www.eprosima.com/XMLSchemas/fastRTPS_Profiles">\n'
            '    <transport_descriptors>\n'
            '        <transport_descriptor>\n'
            '            <transport_id>arm_lan</transport_id>\n'
            '            <type>UDPv4</type>\n'
            '            <interfaceWhiteList>\n'
            '                <address>%s</address>\n'
            '            </interfaceWhiteList>\n'
            '        </transport_descriptor>\n'
            '    </transport_descriptors>\n'
            '    <participant profile_name="arm_lan_participant" is_default_profile="true">\n'
            '        <rtps>\n'
            '            <userTransports>\n'
            '                <transport_id>arm_lan</transport_id>\n'
            '            </userTransports>\n'
            '            <useBuiltinTransports>false</useBuiltinTransports>\n'
            '        </rtps>\n'
            '    </participant>\n'
            '</profiles>\n' % address)


def pi_ros_env(domain):
    """Return a new card's ros.env."""
    lines = ["# The camera computer's ROS settings (scripts/station_env.sh reads them).",
             '# Written by scripts/new_camera_pi_setup.py --stick.',
             'ROS_DOMAIN_ID=%s' % domain,
             'ARM_DDS_PROFILE=%s' % DDS_SETTING]
    lines += ['%s=%s' % pair for pair in PICTURE_SIZE]
    return '\n'.join(lines) + '\n'


def user_settings_script(domain, address):
    """Return USER_SETTINGS for this domain and address."""
    return (USER_SETTINGS.replace('@DOMAIN@', repr(str(domain)))
            .replace('@ADDRESS@', repr(address))
            .replace('@PROFILE@', repr(dds_profile(address)))
            .replace('@SETTING@', repr(DDS_SETTING)))


def nm_settings(target):
    """Return the nmcli settings that hold `target` (e.g. 192.168.0.246/24) on a wired port."""
    return ('ipv4.method manual ipv4.addresses %s ipv4.never-default yes '
            'ipv4.ignore-auto-dns yes ipv6.method disabled connection.autoconnect yes '
            'connection.autoconnect-priority 100' % target)


def address_plan(profiles, target):
    """
    Decide how the camera computer gets the fixed address `target`.

    ('present', name) when a manual profile already holds it; ('modify',
    PROFILE_NAME) when ours exists without it; ('add', PROFILE_NAME) otherwise.
    """
    for profile in profiles:
        if profile['method'] == 'manual' and target in profile['addresses']:
            return 'present', profile['name']
    for profile in profiles:
        if profile['name'] == PROFILE_NAME:
            return 'modify', PROFILE_NAME
    return 'add', PROFILE_NAME


def nm_command(plan, ifname, target):
    """Return the nmcli command that puts `target` on `ifname`, then brings it up."""
    action, name = plan
    if action == 'add':
        make = 'nmcli connection add type ethernet ifname %s con-name %s %s' % (
            shlex.quote(ifname), shlex.quote(name), nm_settings(target))
    elif action == 'modify':
        make = 'nmcli connection modify %s connection.interface-name %s %s' % (
            shlex.quote(name), shlex.quote(ifname), nm_settings(target))
    else:
        raise ValueError('nothing to do for %r' % (plan,))
    return '%s && nmcli connection up %s' % (make, shlex.quote(name))


def sudoers_command():
    """Return the root command that installs SUDOERS_LINE, checked by visudo first."""
    return ('t=$(mktemp) && printf %s {line} > "$t" && visudo -cf "$t" >/dev/null '
            '&& install -m 0440 -o root -g root "$t" {path}; s=$?; rm -f "$t"; exit $s'
            ).format(line=shlex.quote(SUDOERS_LINE), path=SUDOERS_FILE)


def unit_command(path):
    """Return the root command that installs the unit printed into `path`, and enables it."""
    return ('install -m 0644 {p} {unit} && systemctl daemon-reload && '
            'systemctl enable {service}.service; s=$?; rm -f {p}; exit $s'
            ).format(p=shlex.quote(path), unit=UNIT_PATH, service=SERVICE)


def pi_env(kv):
    """Return the camera computer's ros.env as {key: value}, from its facts."""
    values = {}
    for line in kv.get('rosenv', []):
        key, sep, value = line.partition('=')
        if sep and not line.lstrip().startswith('#'):
            values[key.strip()] = value
    return values


def pi_cameras(cameras_yaml, host=HOST_IN_YAML):
    """Return [(id, label, port_path)] for every camera on this camera computer."""
    import yaml
    with open(cameras_yaml, encoding='utf-8') as handle:
        data = yaml.safe_load(handle) or {}
    found = []
    for entry in data.get('cameras', []) or []:
        if entry.get('source') == 'usb' and entry.get('host', HOST_IN_YAML) == host \
                and entry.get('port_path'):
            found.append((entry['id'], entry.get('label', entry['id']),
                          entry['port_path']))
    return found


def port_chain(port_path):
    """Return the USB port chain in a by-path name: '1.1.4.2' from '...usb-0:1.1.4.2:1.0-...'."""
    match = re.search(r'usb-\d+:([\d.]+):', port_path)
    return match.group(1) if match else ''


def pi_socket(chain):
    """Return the camera computer's own socket in a chain ('1.1' of '1.1.4.2'), or ''."""
    parts = chain.split('.')
    return '.'.join(parts[:2]) if len(parts) > 2 else ''


def camera_report(kv, cameras):
    """
    Return ([(status, text)], [ids found in their sockets]) for the cameras.

    status is 'ok', 'fail' or 'info'. A camera missing from its socket is
    named with the cameras found elsewhere; when every camera is found the
    same way under another socket of the camera computer, the hub's own
    cable is what moved, and that is what the line says.
    """
    report = []
    found = []
    paths = {}
    for value in kv.get('v4lpath', []):
        name, _, target = value.partition(' ')
        if name.endswith('video-index0'):
            paths[name] = target
    names = {}
    for value in kv.get('v4lid', []):
        name, _, target = value.partition(' ')
        if name.endswith('video-index0'):
            names[target] = re.sub(r'^usb-|-video-index0$', '', name).replace('_', ' ')
    expected = {port for _, _, port in cameras}
    strays = [p for p in sorted(paths) if p not in expected]
    missing = [c for c in cameras if c[2] not in paths]
    if missing and len(missing) == len(cameras) and strays:
        sockets = {pi_socket(port_chain(p)) for p in strays}
        wanted = {pi_socket(port_chain(c[2])) for c in cameras}
        tails = {port_chain(p).split('.', 2)[-1] for p in strays}
        if len(sockets) == 1 and len(wanted) == 1 and sockets != wanted and \
                all(port_chain(c[2]).split('.', 2)[-1] in tails for c in cameras):
            report.append(('fail', "The cameras' hub is plugged into a different USB socket "
                           'of the camera computer from the one the station knows. Move the '
                           "hub's cable to another of the camera computer's USB sockets, "
                           'then run this again with --check. (The cameras are under socket '
                           '%s; the station expects %s.)'
                           % (sockets.pop(), wanted.pop())))
            return report, found
    for cid, label, port in cameras:
        if port in paths:
            report.append(('ok', '%s camera: found in its socket (USB port %s).'
                           % (label, port_chain(port))))
            found.append(cid)
            continue
        text = ('%s camera: NOT FOUND in its socket (USB port %s). Check its cord is '
                "pushed into the right socket of the cameras' hub, and the hub's power is "
                'on.' % (label, port_chain(port)))
        if strays:
            text += ' Cameras found in other sockets: %s.' % '; '.join(
                '%s in USB port %s' % (names.get(paths[p], 'a camera'), port_chain(p))
                for p in strays)
        report.append(('fail', text))
    return report, found


def power_notes(throttled, alarm='', logged=''):
    """
    Return [(status, text)] for the camera computer's power.

    `throttled` is `vcgencmd get_throttled`'s answer, e.g. '0x50000'. Where it
    gives nothing (it did not work on the first camera Pi's image, runbook s5),
    the Pi's own rpi_volt alarm (`alarm`, '1' or '0') says whether power is
    short now, and the count of the kernel log's under-voltage lines since it
    started (`logged`) says whether it has been.
    """
    try:
        bits = int(throttled, 16)
    except (TypeError, ValueError):
        bits = None
    if bits is not None:
        now, since, whole = bool(bits & 0x1), bool(bits & 0x10000), True
    else:
        now = alarm == '1'
        since = logged.isdigit() and int(logged) > 0
        whole = logged.isdigit()
        if not now and not since and not whole and alarm != '0':
            return [('info', 'Power: could not read the power state.')]
    if now:
        return [('warn', 'Power: the camera computer is short of power NOW (under-voltage). '
                 'Use the official Raspberry Pi power supply, and check its cable.')]
    if since:
        return [('warn', 'Power: the camera computer has been short of power since it '
                 'started (under-voltage). Use the official Raspberry Pi power supply, and '
                 'check its cable: a camera computer short of power stops by itself.')]
    if whole:
        return [('ok', 'Power: no shortage since it started.')]
    return [('ok', 'Power: no shortage now (whether there was one since it started could '
             'not be read).')]


def mounts_under(mounts_text, folder):
    """Return the mount points in /proc/mounts text that sit under `folder`."""
    found = []
    for line in mounts_text.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        point = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), parts[1])
        if point.startswith(folder.rstrip('/') + '/'):
            found.append(point)
    return found


# --- running things ---------------------------------------------------------

class Candidate:
    """A host on the network that answered ssh."""

    def __init__(self, ip, mac, banner, device=''):
        self.ip = str(ip)
        self.mac = mac
        self.banner = banner
        self.device = device
        self.reason = looks_like_pi(mac)

    def __repr__(self):
        return 'Candidate(%s, %s, %r, %s)' % (self.ip, self.mac, self.banner, self.device)


def neighbour(shell, host):
    """Return (mac, device) for `host` from this computer's neighbour table."""
    text = shell.run(['ip', 'neigh', 'show', 'to', str(host)], timeout=5).stdout
    mac = re.search(r'lladdr ([0-9a-f:]{17})', text)
    dev = re.search(r'\bdev (\S+)', text)
    return (mac.group(1) if mac else '', dev.group(1) if dev else '')


def scan(shell, networks, skip):
    """Return a Candidate for every host on `networks` that answers ssh."""
    hosts = [h for net in networks for h in net.hosts() if str(h) not in skip]

    def probe(host):
        banner = common.tcp_open(host, 22)
        if banner is None:
            return None
        mac, device = neighbour(shell, host)
        return Candidate(host, mac, banner.decode('ascii', 'replace').strip(), device)

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        return [c for c in pool.map(probe, hosts) if c is not None]


def silent_pis(shell, device, skip):
    """
    Return the addresses of Raspberry Pis on `device` that the search saw but ssh did not.

    The search's own connections fill the neighbour table: a Pi without an
    SSH server refuses the connection, but its network card has answered.
    """
    text = shell.run(['ip', 'neigh', 'show', 'dev', device], timeout=5).stdout
    found = []
    for line in text.splitlines():
        parts = line.split()
        mac = re.search(r'lladdr ([0-9a-f:]{17})', line)
        if parts and mac and looks_like_pi(mac.group(1)) and parts[0] not in skip:
            found.append(parts[0])
    return found


def picture_check(shell, ids, seconds):
    """Return {id: True/False}: whether each camera's camera_info reached this computer."""
    script = ('set +u; . /opt/ros/jazzy/setup.bash && . %s && exec python3 - "$@"'
              % shlex.quote(str(STATION_ENV)))
    done = shell.run(['bash', '-c', script, 'picture_check', str(seconds)] + list(ids),
                     stdin=PICTURE_CHECK, timeout=seconds + 60)
    seen = {}
    for line in done.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == 'picture':
            seen[parts[1]] = parts[2] == 'yes'
    return {cid: seen.get(cid) for cid in ids}, done


# --- the steps --------------------------------------------------------------

class Setup:
    """One run: find the camera computer, set it up, check it."""

    def __init__(self, ui, shell, args, home, workdir, scanner=scan, clock=time,
                 tcp=None, pictures=picture_check, cameras_yaml=CAMERAS_YAML):
        self.ui = ui
        self.shell = shell
        self.args = args
        self.home = Path(home)
        self.workdir = Path(workdir)
        self.scanner = scanner
        self.clock = clock
        self.tcp = tcp or (lambda host: common.tcp_open(host, 22))
        self.pictures = pictures
        self.cameras_yaml = cameras_yaml
        self.env = common.read_ros_env(self.home / '.config' / 'arm_station' / 'ros.env',
                                       os.environ)
        self.host = self.env.get('CAMERA_PI_HOST') or DEFAULT_PI_HOST
        self.domain = self.env.get('ROS_DOMAIN_ID', '')
        self.password = None
        self.facts = {}
        self.host_keys = []

    def link(self, address, trust='station', password=None, pinned_keys=()):
        """Return an ssh link to the camera computer's user."""
        return common.ArmLink(self.shell, address, self.workdir, trust=trust,
                              password=password, pinned_keys=pinned_keys, user=PI_USER)

    # step 1
    def check_station(self):
        """Return False when this computer cannot do the job."""
        ui = self.ui
        ui.step(1, STEPS[0])
        running = self.shell.run(['ps', '-C', ','.join(common.STATION_PROCESSES),
                                  '-o', 'pid=,comm='], timeout=10).stdout.split('\n')
        running = [line.split()[1] for line in running if len(line.split()) == 2]
        if running and not self.args.check:
            ui.fail('The station is still open (%s running). Close it with SHUT DOWN '
                    'first, then run this again.' % ', '.join(sorted(set(running))))
            return False
        if running:
            ui.info('The station is open. That is fine for a check.')
        else:
            ui.ok('The station is closed.')
        if not re.fullmatch(r'\d+', self.domain):
            ui.fail("This computer's ROS settings (~/.config/arm_station/ros.env) have no "
                    'ROS_DOMAIN_ID, so the camera computer cannot be given the same. Tell '
                    'the team.')
            return False
        self.key = self.station_key()
        if self.key is None:
            return False
        interfaces = common.station_interfaces(
            self.shell.run(['ip', '-o', '-4', 'addr', 'show'], timeout=10).stdout)
        self.device, self.own_ip, self.networks = common.arm_side(interfaces, self.host)
        if self.device is None:
            ui.fail("This computer has no address on the camera computer's network, so it "
                    'cannot reach it at %s. Is the cable from this computer to the router '
                    'in? Otherwise its network is not set up as the station needs: tell '
                    'the team (docs/control-panel.md, "The panel\'s cable").' % self.host)
            return False
        ui.ok("This computer is on the camera computer's network: %s, on %s."
              % (self.own_ip, self.device))
        return True

    def station_key(self):
        """Return this computer's public key, making one if it has none."""
        config = self.shell.run(['ssh', '-G', '%s@%s' % (PI_USER, self.host)],
                                timeout=10).stdout
        files = [os.path.expanduser(line.split(None, 1)[1])
                 for line in config.splitlines() if line.startswith('identityfile ')]
        for path in files:
            pub = Path(path + '.pub')
            if Path(path).exists() and pub.exists():
                self.ui.ok('This computer has its SSH key (%s).' % pub)
                return pub.read_text(encoding='utf-8').strip()
        if self.args.check:
            self.ui.fail('This computer has no SSH key, so the station cannot reach the '
                         'camera computer. Run this without --check to make one.')
            return None
        path = self.home / '.ssh' / 'id_ed25519'
        (self.home / '.ssh').mkdir(mode=0o700, exist_ok=True)
        made = self.shell.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '',
                               '-f', str(path)], timeout=30)
        if made.returncode != 0:
            self.ui.fail('This computer has no SSH key, and making one failed: %s'
                         % made.stderr.strip())
            return None
        self.ui.changed('This computer had no SSH key; made one (%s.pub)' % path)
        return Path(str(path) + '.pub').read_text(encoding='utf-8').strip()

    # step 2
    def find(self):
        """
        Find the camera computer: return (kind, address), or None to stop.

        kind is 'ready' when this computer's key opens it, and 'new' when it
        has to be logged in to with its password.
        """
        ui = self.ui
        ui.step(2, STEPS[1])
        if self.args.address:
            ui.info('Using the address you gave: %s.' % self.args.address)
            kind = self.classify(self.args.address)
            return (kind, self.args.address) if kind else None
        kind = self.classify(self.host) if self.tcp(self.host) is not None else None
        if self.args.check:
            if kind == 'ready':
                return ('ready', self.host)
            ui.fail('No camera computer the station can log in to answers at %s. Is its '
                    'plug on (Power Switches, CAMERAS), and has it had three minutes to start? '
                    'If it is a new one, run this without --check.' % self.host)
            return None
        if kind is None:
            address = self.search_until_found()
            if address is None:
                return None
            # The old card in a new board already has this computer's key.
            kind = self.classify(address)
            return (kind, address) if kind else None
        others = self.search()
        if others:
            ui.fail('Two camera computers are on the network: one at %s and one at %s. The '
                    'old one is still connected. Unplug its network cable, then run this '
                    'again.' % (self.host, ', '.join(c.ip for c in others)))
            return None
        ui.info('No other camera computer is on the network.')
        return (kind, self.host)

    def skip(self):
        """Return the addresses the search never offers as the camera computer."""
        return {str(self.own_ip), self.host, PANEL_PI_HOST}

    def search(self):
        """Return the hosts on the network, except its address, that look like a Raspberry Pi."""
        self.ui.say("  Searching the exhibit's network for the camera computer (%s)..."
                    % ', '.join(str(n) for n in self.networks))
        found = self.scanner(self.shell, self.networks, self.skip())
        for c in found:
            self.ui.log('  ssh answers at %s, MAC %s, %r, on %s'
                        % (c.ip, c.mac or '?', c.banner, c.device or '?'))
        return [c for c in found if c.reason and c.device in ('', self.device)]

    def search_until_found(self):
        """Search until one camera computer is found: return its address, or None."""
        ui = self.ui
        while True:
            pis = self.search()
            if len(pis) == 1:
                pi = pis[0]
                ui.ok('Found a camera computer at %s (%s, network card %s).'
                      % (pi.ip, pi.reason, pi.mac or 'unknown'))
                return pi.ip
            if len(pis) > 1:
                ui.say('  More than one computer looks like a camera computer:')
                for i, pi in enumerate(pis, 1):
                    ui.say('    %d. %s (%s, %s)' % (i, pi.ip, pi.reason, pi.mac))
                choice = ui.ask('Type the number of the camera computer, then press Enter: ')
                if choice.isdigit() and 1 <= int(choice) <= len(pis):
                    return pis[int(choice) - 1].ip
                ui.fail('No camera computer was chosen.')
                return None
            silent = silent_pis(self.shell, self.device, self.skip())
            if silent:
                ui.warn('A Raspberry Pi answers at %s, but not to SSH: its card has not been '
                        'prepared for the station. Prepare it as the manual says ("New '
                        'Card"), then run this again.' % ', '.join(silent))
            else:
                ui.warn('No camera computer found on the network.')
            ui.say('  Check that: its plug is ON (Power Switches, CAMERAS); its power supply '
                   'is in its USB-C socket; its network cable goes to the router; and it '
                   'has had three minutes to start.')
            if not ui.yes('Search again?'):
                typed = ui.ask("If you know the camera computer's address, type it (or "
                               'just press Enter to stop): ')
                if not typed:
                    ui.fail('The camera computer was not found.')
                    return None
                return typed

    def classify(self, address):
        """Return 'ready' if this computer's key opens the camera computer, 'new' if not."""
        probe = self.link(address, trust='scratch').run('true', timeout=20)
        if probe.returncode == 0:
            self.ui.ok("The camera computer at %s already has this computer's key." % address)
            return 'ready'
        if 'Permission denied' in probe.stderr:
            self.ui.info("The camera computer at %s does not have this computer's key yet."
                         % address)
            return 'new'
        self.ui.fail('Nothing answers SSH at %s: %s'
                     % (address, common.last_line(probe.stderr) or 'no answer'))
        return None

    # step 3
    def log_in(self, address):
        """Put this computer's key on the camera computer with its password."""
        ui = self.ui
        ui.step(3, STEPS[2])
        ui.say("  Type the camera computer's password, then press Enter. It is the")
        ui.say('  password of its user "%s", chosen when its card was made.' % PI_USER)
        ui.say('  Nothing shows as you type.')
        for _ in range(3):
            password = ui.password('Password: ')
            done = self.link(address, trust='scratch', password=password).run(
                'KEY=%s bash -s' % shlex.quote(self.key), stdin=common.INSTALL_KEY,
                timeout=40)
            if done.returncode == 0 and 'KEY_' in done.stdout:
                self.password = password
                if 'KEY_ADDED' in done.stdout:
                    ui.changed("Logged in. This computer's key is now on the camera computer")
                else:
                    ui.ok("Logged in. This computer's key was already on it.")
                check = self.link(address, trust='scratch').run('true', timeout=20)
                if check.returncode != 0:
                    ui.fail('The key went on, but logging in with it failed: %s'
                            % check.stderr.strip())
                    return False
                return True
            if 'Permission denied' in done.stderr:
                ui.say('  That password did not work. Try again.')
                continue
            ui.fail('Could not log in to the camera computer at %s: %s'
                    % (address, done.stderr.strip()))
            return False
        ui.fail('The password did not work three times. Find the password, then run this '
                'again.')
        return False

    def read_facts(self, link):
        """Read the camera computer's facts (read only). False if it would not answer."""
        done = link.run('bash -s', stdin=FACTS, timeout=60)
        self.ui.log('--- facts from %s ---\n%s\n--- end ---' % (link.host, done.stdout))
        if done.returncode != 0 or 'user=' not in done.stdout:
            self.ui.fail('The camera computer did not answer a read: %s'
                         % done.stderr.strip())
            return False
        self.facts = common.parse_kv(done.stdout)
        self.host_keys = self.facts.get('hostkey', [])
        return True

    def sudo(self, link, command, timeout=60):
        """Run `command` as root on the camera computer, with its password when sudo wants it."""
        need_password = common.first(self.facts, 'sudo_all') != 'yes'
        if need_password and self.password is None:
            self.password = self.ui.password('The camera computer asks for its password for '
                                             'this. Password: ')
        stdin = (self.password + '\n') if need_password else None
        return link.run(common.as_root(command, need_password), stdin=stdin, timeout=timeout)

    def prepared(self):
        """Report what only a prepared card has. False if the card cannot be used."""
        ui = self.ui
        facts = self.facts
        model = common.first(facts, 'model')
        good = True
        if 'Raspberry Pi 4' in model:
            ui.ok('The board: %s.' % model)
        elif 'Raspberry Pi' in model:
            ui.fail('The board is a %s. The station needs a Raspberry Pi 4 Model B: the '
                    "cameras' list names a Pi 4's USB sockets." % model)
            good = False
        else:
            ui.warn('The board says it is "%s", not a Raspberry Pi 4.' % (model or 'unknown'))
        if common.first(facts, 'codename') == 'noble':
            ui.ok('Its system: %s.' % common.first(facts, 'os'))
        else:
            ui.fail('Its system is %s. The station needs Ubuntu 24.04: prepare a new card as '
                    'the manual says ("New Card").' % (common.first(facts, 'os') or 'unknown'))
            good = False
        missing = [what for key, what in (('ros', 'ROS 2'), ('built', "the station's built code"),
                                          ('run_cameras', 'the camera program'))
                   if common.first(facts, key) != 'yes']
        if missing:
            ui.fail('This card has no %s on it: it was not prepared. Prepare it somewhere with '
                    'internet, as the manual says ("New Card").' % ' and no '.join(missing))
            good = False
        else:
            ui.ok("ROS 2 and the station's camera program are on it (code %s)."
                  % (common.first(facts, 'commit') or 'of unknown version'))
        return good

    # step 4
    def set_up(self, address):
        """Make the camera computer what the station needs. Return its address, or None."""
        ui = self.ui
        ui.step(4, STEPS[3])
        link = self.link(address, trust='scratch')
        if not self.read_facts(link):
            return None
        ui.info('The camera computer: %s.' % (common.first(self.facts, 'hostname') or '?'))
        if not self.prepared():
            return None
        if self.args.check:
            self.report_setup(address)
            return address
        groups = common.first(self.facts, 'groups').split()
        if 'video' in groups:
            ui.ok('Its user can open the cameras (video).')
        else:
            done = self.sudo(link, 'usermod -aG video %s' % PI_USER)
            if done.returncode == 0:
                ui.changed('Its user can now open the cameras (video)')
            else:
                ui.fail('Could not add its user to video: %s' % done.stderr.strip())
        if common.first(self.facts, 'sudo_shutdown') == 'yes':
            ui.ok('The station can shut it down.')
        else:
            done = self.sudo(link, sudoers_command())
            if done.returncode == 0:
                ui.changed('The station can now shut it down (%s)' % SUDOERS_FILE)
            else:
                ui.fail('Could not let the station shut it down: %s' % done.stderr.strip())
        self.write_settings(link)
        if common.first(self.facts, 'target') == 'multi-user.target':
            ui.ok('It starts without a desktop.')
        else:
            done = self.sudo(link, 'systemctl set-default multi-user.target')
            if done.returncode == 0:
                ui.changed('It now starts without a desktop, which leaves the cameras its '
                           'power and time')
            else:
                ui.fail('Could not make it start without a desktop: %s' % done.stderr.strip())
        self.install_service(link)
        target = '%s/%d' % (self.host, PI_PREFIX)
        plan = address_plan(common.ethernet_profiles(self.facts), target)
        if plan[0] == 'present' and address == self.host:
            ui.ok('It keeps its fixed address %s (profile "%s").' % (self.host, plan[1]))
        else:
            address = self.move_address(link, address, plan, target)
            if address is None:
                return None
        self.trust_on_station(address)
        return address

    def write_settings(self, link):
        """Write the camera computer's ros.env and fastdds.xml (as its user, no sudo)."""
        ui = self.ui
        done = link.run('python3 -', stdin=user_settings_script(self.domain, self.host),
                        timeout=30)
        ui.log('  settings: %d %s %s' % (done.returncode, done.stdout, done.stderr))
        if done.returncode != 0 or 'SETTINGS DONE' not in done.stdout:
            ui.fail('Could not write its ROS settings: %s'
                    % (common.last_line(done.stderr) or 'no answer'))
            return
        if 'CHANGED fastdds.xml' in done.stdout:
            ui.changed('Its ROS traffic now stays on its network cable (fastdds.xml, %s)'
                       % self.host)
        else:
            ui.ok('Its ROS traffic stays on its network cable (fastdds.xml).')
        changed = re.search(r'CHANGED ros\.env (\S+)', done.stdout)
        if changed:
            ui.changed("Its ROS settings now match this computer's (ros.env: %s)"
                       % changed.group(1).replace(',', ', '))
        else:
            ui.ok("Its ROS settings match this computer's (ROS_DOMAIN_ID %s)." % self.domain)

    def install_service(self, link):
        """Install and enable the camera service from the Pi's own run_cameras.sh."""
        ui = self.ui
        if common.first(self.facts, 'service_enabled') == 'enabled':
            ui.ok('Its camera service starts by itself.')
            return
        printed = link.run(PRINT_UNIT, timeout=30)
        match = re.search(r'^UNIT (\S+)$', printed.stdout, re.M)
        if not match:
            ui.fail('Its camera service is not installed, and its camera program could not '
                    'describe it (%s). Prepare the card again, as the manual says ("New '
                    'Card").' % (common.last_line(printed.stderr) or 'no answer'))
            return
        done = self.sudo(link, unit_command(match.group(1)))
        if done.returncode == 0:
            ui.changed('Its camera service is installed and starts by itself (%s)' % SERVICE)
        else:
            ui.fail('Could not install its camera service: %s' % done.stderr.strip())

    def report_setup(self, address):
        """--check: say which of the set-up items the camera computer has, changing nothing."""
        ui = self.ui
        facts = self.facts
        fix = ' Run this without --check.'
        if 'video' in common.first(facts, 'groups').split():
            ui.ok('Its user can open the cameras (video).')
        else:
            ui.fail('Its user is not in the video group, so the cameras may be refused.' + fix)
        if common.first(facts, 'sudo_shutdown') == 'yes':
            ui.ok('The station can shut it down.')
        else:
            ui.fail('The station cannot shut it down safely.' + fix)
        env = pi_env(facts)
        if env.get('ROS_DOMAIN_ID') == self.domain:
            ui.ok("Its ROS settings match this computer's (ROS_DOMAIN_ID %s)." % self.domain)
        else:
            ui.fail("Its ROS_DOMAIN_ID is %s and this computer's is %s: the station would not "
                    'hear its cameras.' % (env.get('ROS_DOMAIN_ID') or 'not set', self.domain)
                    + fix)
        if env.get('ARM_CAMERA_HOST', 'pi').strip() not in ('', 'pi'):
            ui.fail('It is set up as another camera computer (ARM_CAMERA_HOST=%s), so it '
                    'starts none of these cameras.' % env['ARM_CAMERA_HOST'] + fix)
        if facts.get('ddsaddr', []) == [self.host] and env.get('ARM_DDS_PROFILE'):
            ui.ok('Its ROS traffic stays on its network cable (fastdds.xml).')
        else:
            ui.fail('Its ROS traffic is not kept to its network cable (fastdds.xml names %s).'
                    % (', '.join(facts.get('ddsaddr', [])) or 'nothing') + fix)
        if common.first(facts, 'target') == 'multi-user.target':
            ui.ok('It starts without a desktop.')
        else:
            ui.warn('It starts with a desktop, which takes the cameras power and time.' + fix)
        if common.first(facts, 'service_enabled') == 'enabled':
            ui.ok('Its camera service starts by itself.')
        else:
            ui.fail('Its camera service does not start by itself.' + fix)
        plan = address_plan(common.ethernet_profiles(facts), '%s/%d' % (self.host, PI_PREFIX))
        if plan[0] == 'present':
            ui.ok('It has its fixed address %s (profile "%s").' % (self.host, plan[1]))
        else:
            ui.warn("It holds %s only by the router's reservation, which names its network "
                    'card: on a new board it would not.%s' % (self.host, fix))
        station = self.link(address, trust='station').run('true', timeout=20)
        if station.returncode == 0:
            ui.ok('This computer logs in to it as the station does.')
        else:
            ui.fail("The station's own login to it fails (%s)."
                    % common.last_line(station.stderr) + fix)

    def move_address(self, link, address, plan, target):
        """Give the camera computer its fixed address and find it there."""
        ui = self.ui
        ifname = common.wired_device(self.facts, address) or 'eth0'
        if plan[0] == 'present':
            command = 'nmcli connection up %s' % shlex.quote(plan[1])
        else:
            command = nm_command(plan, ifname, target)
        ui.say('  Moving the camera computer to its fixed address %s. The connection drops '
               'while it moves.' % self.host)
        done = self.sudo(link, common.detached(command), timeout=30)
        ui.log('  sudo %s -> %d %s' % (command, done.returncode, done.stderr.strip()))
        if done.returncode != 0:
            ui.fail('The camera computer refused the address change: %s' % done.stderr.strip())
            return None
        pinned = self.link(self.host, trust='pinned', pinned_keys=self.host_keys)
        start = self.clock.monotonic()
        while self.clock.monotonic() - start < WAIT_ADDRESS_S:
            if pinned.run('true', timeout=15).returncode == 0:
                ui.end_wait()
                ui.changed('The camera computer now answers at its fixed address %s'
                           % self.host)
                return self.host
            ui.wait('waiting for the camera computer at %s' % self.host,
                    self.clock.monotonic() - start)
            self.clock.sleep(3)
        ui.end_wait()
        ui.fail('The camera computer did not come back at %s. Switch CAMERAS off and on with '
                'Power Switches, wait three minutes, and run this again.' % self.host)
        return None

    def trust_on_station(self, address):
        """Make this computer's own ssh accept the camera computer's host key."""
        ui = self.ui
        station = self.link(address, trust='station')
        test = station.run('true', timeout=20)
        if test.returncode == 0:
            ui.ok("This computer already trusts the camera computer's identity.")
            return True
        if 'Host key verification failed' not in test.stderr \
                and 'REMOTE HOST IDENTIFICATION HAS CHANGED' not in test.stderr:
            ui.fail('This computer cannot log in to it as the station does: %s'
                    % test.stderr.strip())
            return False
        config = self.shell.run(['ssh', '-G', '%s@%s' % (PI_USER, address)],
                                timeout=10).stdout
        files = [line.split()[1] for line in config.splitlines()
                 if line.startswith('userknownhostsfile ')]
        known = Path(os.path.expanduser(files[0] if files else '~/.ssh/known_hosts'))
        known.parent.mkdir(mode=0o700, exist_ok=True)
        if known.exists():
            self.shell.run(['ssh-keygen', '-R', address, '-f', str(known)], timeout=10)
        with open(known, 'a', encoding='utf-8') as handle:
            for key in self.host_keys:
                handle.write('%s %s\n' % (address, key))
        os.chmod(known, 0o600)
        again = station.run('true', timeout=20)
        if again.returncode == 0:
            ui.changed("This computer now trusts the new camera computer (the old one's key "
                       'for %s was removed from %s)' % (address, known))
            return True
        ui.fail('This computer still cannot log in to it: %s' % again.stderr.strip())
        return False

    # step 5
    def restart(self, address):
        """Restart the camera computer and wait for it to come back by itself."""
        ui = self.ui
        ui.step(5, STEPS[4])
        if self.args.check or self.args.no_restart:
            ui.info('Skipped.')
            return True
        ui.say('  The camera computer is restarted once, to prove it comes back at its')
        ui.say('  address with its cameras by itself, as it must every morning. About')
        ui.say('  three minutes.')
        if not ui.yes('Restart the camera computer now?'):
            ui.info('Skipped: restart it before the station uses it, to be sure.')
            return True
        link = self.link(address, trust='station')
        asked = self.clock.monotonic()
        done = self.sudo(link, common.detached('shutdown -r now'), timeout=30)
        if done.returncode != 0:
            ui.fail('The camera computer refused to restart: %s'
                    % common.last_line(done.stderr))
            return False
        start = self.clock.monotonic()
        while self.clock.monotonic() - start < WAIT_DOWN_S:
            if self.tcp(address) is None:
                break
            ui.wait('waiting for the camera computer to stop', self.clock.monotonic() - start)
            self.clock.sleep(2)
        start = self.clock.monotonic()
        while self.clock.monotonic() - start < WAIT_UP_S:
            up = link.run("cut -d' ' -f1 /proc/uptime", timeout=15)
            if up.returncode == 0:
                ui.end_wait()
                try:
                    uptime = float(up.stdout.split()[0])
                except (IndexError, ValueError):
                    uptime = None
                if uptime is not None and uptime > self.clock.monotonic() - asked + 30:
                    ui.fail('The camera computer answers at %s but has been up %.0f s: it '
                            'did not restart.' % (address, uptime))
                    return False
                ui.ok('The camera computer restarted and came back at %s by itself.' % address)
                return True
            ui.wait('waiting for the camera computer to start', self.clock.monotonic() - start)
            self.clock.sleep(5)
        ui.end_wait()
        ui.fail('The camera computer did not come back at %s within %d s of restarting. '
                'Check its plug is on (Power Switches, CAMERAS), then run this again.'
                % (address, WAIT_UP_S))
        return False

    # step 6
    def check(self, address):
        """Read the camera computer and its cameras, changing nothing."""
        ui = self.ui
        ui.step(6, STEPS[5])
        link = self.link(address, trust='station')
        if not self.read_facts(link):
            return
        if common.first(self.facts, 'service_active') == 'active':
            ui.ok('Its camera service is running.')
        else:
            ui.fail('Its camera service is not running (%s). Restart the camera computer: '
                    'run this again and answer y to the restart, or switch CAMERAS off and on '
                    'in Power Switches.'
                    % (common.first(self.facts, 'service_active') or 'unknown'))
        for status, text in power_notes(common.first(self.facts, 'throttled'),
                                        common.first(self.facts, 'volt_alarm'),
                                        common.first(self.facts, 'undervoltage_logged')):
            ui.mark(status, text)
        mine = self.shell.run(['git', '-C', str(REPO), 'rev-parse', '--short=7', 'HEAD'],
                              timeout=10).stdout.strip()
        theirs = common.first(self.facts, 'commit')
        if mine and theirs and mine != theirs:
            ui.info("Its copy of the station's code is %s; this computer's is %s. That "
                    "matters only if the cameras' list has changed between them."
                    % (theirs, mine))
        try:
            cameras = pi_cameras(self.cameras_yaml)
        except (OSError, ImportError) as exc:
            ui.warn("Could not read the cameras' list (%s): %s" % (self.cameras_yaml, exc))
            return
        report, found = camera_report(self.facts, cameras)
        for status, text in report:
            ui.mark(status, text)
        if not found:
            return
        ui.say('  Waiting for the pictures to reach this computer (up to %d s)...'
               % WAIT_PICTURES_S)
        seen, done = self.pictures(self.shell, found, WAIT_PICTURES_S)
        ui.log('  picture check: %d\n%s\n%s' % (done.returncode, done.stdout, done.stderr))
        labels = {cid: label for cid, label, _ in cameras}
        for cid in found:
            if seen.get(cid):
                ui.ok('%s camera: its pictures reach this computer.' % labels[cid])
            elif seen.get(cid) is None:
                ui.warn('%s camera: could not check its pictures here (%s).'
                        % (labels[cid], common.last_line(done.stderr) or 'no answer'))
            else:
                ui.fail('%s camera: no pictures reached this computer in %d s. If the others '
                        'came, try RESTART CAMERAS once the station is open.'
                        % (labels[cid], WAIT_PICTURES_S))

    def summary(self, address):
        """Say how it went, and what to do next."""
        ui = self.ui
        ui.say('')
        ui.say('=' * 64)
        if ui.changes:
            ui.say('Changed:')
            for text in ui.changes:
                ui.say('  - ' + text)
        if ui.failures:
            ui.say('NOT READY: %d problem(s) to fix:' % len(ui.failures))
            for text in ui.failures:
                ui.say('  - ' + text)
            ui.say('Fix them, then run this again: what is already done is skipped.')
        elif address:
            ui.say('READY: the station can use the camera computer at %s.' % address)
            ui.say("Next: open the station and look at the cameras window, as the manual's")
            ui.say('"Camera Computer Replacement" page says.')
        if ui.warnings:
            ui.say('To tell the team (the cameras can still be used):')
            for text in ui.warnings:
                ui.say('  - ' + text)
        if ui.log_path:
            ui.say('A record of this run is in %s' % ui.log_path)
        ui.say('=' * 64)

    def run(self):
        """Do the whole job. Return the exit status: 0 ready, 1 problems, 2 stopped early."""
        ui = self.ui
        ui.say('Set up a new camera computer for the station')
        ui.say("This finds the camera computer on the exhibit's network, puts on it what")
        ui.say('the station needs, and checks it and its cameras.')
        if self.args.check:
            ui.say('(--check: nothing is changed, on it or on this computer.)')
        if not self.check_station():
            self.summary(None)
            return 2
        found = self.find()
        if not found:
            self.summary(None)
            return 2
        kind, address = found
        if kind == 'new':
            if self.args.check:
                ui.fail('The camera computer at %s is not set up for the station yet: run '
                        'this without --check.' % address)
                self.summary(None)
                return 2
            if not self.args.yes and not ui.yes(
                    'Set up the camera computer at %s for the station?' % address):
                ui.info('Stopped before changing anything.')
                self.summary(None)
                return 2
            if not self.log_in(address):
                self.summary(None)
                return 2
        else:
            ui.step(3, STEPS[2])
            ui.ok("Nothing to do: this computer's key already opens it.")
        address = self.set_up(address)
        if address is None:
            self.summary(None)
            return 2
        if not ui.failures:
            self.restart(address)
        self.check(address)
        self.summary(address)
        return 1 if ui.failures else 0


# --- the USB stick for a new card --------------------------------------------

def choose_stick(ui, given, home, mounts='/proc/mounts', user=None):
    """
    Return the folder to write to: `given`, or the one USB stick plugged in.

    `given` is a folder, or 'auto' for a stick under /media/<user>. With
    several sticks it asks which. None, said as a FAIL, when there is none.
    """
    if given != 'auto':
        target = Path(given)
    else:
        user = user or os.environ.get('USER') or Path(home).name
        try:
            text = Path(mounts).read_text(encoding='utf-8')
        except OSError:
            text = ''
        sticks = mounts_under(text, '/media/%s' % user)
        if not sticks:
            ui.fail('No USB stick found. Plug one in, wait until it shows in the Files '
                    'window, then run this again.')
            return None
        if len(sticks) > 1:
            ui.say('  More than one USB stick is plugged in:')
            for i, stick in enumerate(sticks, 1):
                ui.say('    %d. %s' % (i, stick))
            choice = ui.ask('Type the number of the one to use, then press Enter: ')
            if not (choice.isdigit() and 1 <= int(choice) <= len(sticks)):
                ui.fail('No stick was chosen.')
                return None
            sticks = [sticks[int(choice) - 1]]
        target = Path(sticks[0])
    if not target.is_dir() or not os.access(target, os.W_OK):
        ui.fail('Cannot write to %s.' % target)
        return None
    return target


def make_stick(ui, shell, args, home, mounts='/proc/mounts', user=None):
    """Write what camera_pi_prepare.sh needs onto a USB stick. Return the exit status."""
    ui.say('Put what a new camera computer needs onto a USB stick')
    env = common.read_ros_env(Path(home) / '.config' / 'arm_station' / 'ros.env', os.environ)
    domain = env.get('ROS_DOMAIN_ID', '')
    host = env.get('CAMERA_PI_HOST') or DEFAULT_PI_HOST
    if not re.fullmatch(r'\d+', domain):
        ui.fail("This computer's ros.env has no ROS_DOMAIN_ID. Tell the team.")
        return 2
    target = choose_stick(ui, args.stick, home, mounts, user)
    if target is None:
        return 2
    key_path = None
    config = shell.run(['ssh', '-G', '%s@%s' % (PI_USER, host)], timeout=10).stdout
    for line in config.splitlines():
        if line.startswith('identityfile '):
            path = Path(os.path.expanduser(line.split(None, 1)[1]))
            if path.exists() and Path(str(path) + '.pub').exists():
                key_path = Path(str(path) + '.pub')
                break
    if key_path is None:
        key_path = Path(home) / '.ssh' / 'id_ed25519.pub'
        key_path.parent.mkdir(mode=0o700, exist_ok=True)
        made = shell.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f',
                          str(key_path)[:-4]], timeout=30)
        if made.returncode != 0:
            ui.fail('This computer has no SSH key, and making one failed: %s'
                    % made.stderr.strip())
            return 2
        ui.changed('This computer had no SSH key; made one (%s)' % key_path)
    git = ['git', '-C', str(REPO)]
    commit = shell.run(git + ['rev-parse', 'HEAD'], timeout=10).stdout.strip()
    branch = shell.run(git + ['rev-parse', '--abbrev-ref', 'HEAD'], timeout=10).stdout.strip()
    origin = shell.run(git + ['remote', 'get-url', 'origin'], timeout=10).stdout.strip()
    dirty = shell.run(git + ['status', '--porcelain', '--untracked-files=no'],
                      timeout=30).stdout.strip()
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        ui.fail("Could not read this computer's copy of the station's code (%s)." % REPO)
        return 2
    if dirty:
        ui.warn("This computer's copy of the code has changes that are not committed. The "
                'stick carries the last commit, %s, without them.' % commit[:7])
    folder = target / STICK_FOLDER
    folder.mkdir(exist_ok=True)
    bundle = folder / 'arm_ws.bundle'
    refs = ['HEAD'] + ([branch] if branch and branch != 'HEAD' else [])
    ui.say("  Copying the station's code onto the stick...")
    made = shell.run(git + ['bundle', 'create', str(bundle)] + refs, timeout=600)
    check = shell.run(git + ['bundle', 'verify', str(bundle)], timeout=300)
    if made.returncode != 0 or check.returncode != 0:
        ui.fail('Could not copy the code onto the stick: %s'
                % common.last_line(made.stderr or check.stderr))
        return 2
    settings = {
        'PI_USER': PI_USER,
        'PI_ADDRESS': host,
        'PI_PREFIX': str(PI_PREFIX),
        'PROFILE_NAME': PROFILE_NAME,
        'NM_SETTINGS': nm_settings('%s/%d' % (host, PI_PREFIX)),
        'SERVICE': SERVICE,
        'SUDOERS_FILE': SUDOERS_FILE,
        'BRANCH': branch if branch and branch != 'HEAD' else 'main',
        'STATION_COMMIT': commit,
        'ORIGIN_URL': origin,
        'MADE': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
    }
    files = {
        'settings.env': ''.join('%s=%s\n' % (k, shlex.quote(v)) for k, v in settings.items()),
        'ros.env': pi_ros_env(domain),
        'fastdds.xml': dds_profile(host),
        'arm-camera-power': SUDOERS_LINE,
        'station_key.pub': key_path.read_text(encoding='utf-8').strip() + '\n',
        'README.txt': (
            'What a new camera computer for the robot arm exhibit needs, made on the\n'
            'station computer on %s by scripts/new_camera_pi_setup.py --stick.\n\n'
            'On the new camera computer, with internet, paste this into a terminal:\n\n'
            '    bash /media/$USER/*/%s/camera_pi_prepare.sh\n\n'
            'The teachers\' manual says the rest ("Camera Computer Replacement").\n'
            % (settings['MADE'], STICK_FOLDER)),
    }
    for name, text in files.items():
        tmp = folder / (name + '.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, folder / name)
    shutil.copyfile(PREPARE_SCRIPT, folder / 'camera_pi_prepare.sh')
    shell.run(['sync'], timeout=120)
    ui.ok("The stick holds the station's code (%s) and the camera computer's settings, in "
          'its folder %s.' % (commit[:7], STICK_FOLDER))
    ui.say('')
    ui.say('READY: eject the stick (the arrow beside it in the Files window), then take')
    ui.say('it to the new camera computer, as the manual says.')
    return 0


def main(argv=None):
    """Parse the arguments and run."""
    parser = argparse.ArgumentParser(
        description='Set up a replacement camera computer for the station, and check it. '
                    'Run it on the station computer.')
    parser.add_argument('--check', action='store_true',
                        help='only check the camera computer at its address; change nothing')
    parser.add_argument('--stick', nargs='?', const='auto',
                        help='put what a new card needs on a USB stick (or the folder given)')
    parser.add_argument('--address', help="the camera computer's address, if known; skips "
                        'the search')
    parser.add_argument('--no-restart', action='store_true',
                        help='do not restart it to test that it comes back')
    parser.add_argument('--yes', action='store_true',
                        help='do not ask before setting it up')
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        sys.exit("Run this as the station's own user, not with sudo.")
    for tool in ('ssh', 'ssh-keygen', 'ip', 'ps', 'git'):
        if shutil.which(tool) is None:
            sys.exit('This computer has no %s, which this needs.' % tool)
    home = Path.home()
    logs = home / '.local' / 'share' / 'arm_station' / 'new_camera_pi_setup'
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / ('%s.log' % datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S'))
    ui = common.Ui(log_path, sys.stdout.isatty(), steps=STEPS)
    ui.log('new_camera_pi_setup.py %s, from %s' % (' '.join(argv or sys.argv[1:]), REPO))
    if args.stick:
        try:
            return make_stick(ui, common.Shell(), args, home)
        except KeyboardInterrupt:
            ui.say('')
            ui.say('Stopped. Run it again to make the stick.')
            return 2
    with tempfile.TemporaryDirectory(prefix='new_camera_pi_setup_') as workdir:
        try:
            return Setup(ui, common.Shell(), args, home, workdir).run()
        except KeyboardInterrupt:
            ui.say('')
            ui.say('Stopped. Run it again to carry on: what is done is skipped.')
            return 2


if __name__ == '__main__':
    sys.exit(main())
