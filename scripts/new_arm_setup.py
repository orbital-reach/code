#!/usr/bin/env python3
"""
Set up a replacement robot arm for the station, and check it. Nothing moves.

Run it on the STATION COMPUTER, with the station closed and the new arm
switched on and cabled to the trailer's router. It needs no internet:
everything goes over the trailer's own network.

    ~/arm_ws/scripts/new_arm_setup.py            find the new arm, set it up, check it
    ~/arm_ws/scripts/new_arm_setup.py --check    check the arm the station uses; change nothing
    ~/arm_ws/scripts/new_arm_setup.py --address 192.168.0.57    skip the search

The teachers' manual has the step by step ("Arm Replacement"); the
engineering notes are docs/mycobot-hardware.md section 15.

WHAT A NEW myCobot 280 JN NEEDS, which the old one had. Each is checked
first and done only when missing, so it is safe to run again:

1. The station computer's SSH key in er's ~/.ssh/authorized_keys (the undo
   table's row 1). Every station program reaches the arm by ssh with
   BatchMode, which never stops to ask for a password.
2. er in the dialout group (row 21). The flashlight's board and the lidar's
   adapter are /dev/ttyUSB* devices, which belong to dialout.
3. The fixed address MYCOBOT_HOST (192.168.50.2) on its wired port, as the
   old arm's `laptop-direct` NetworkManager profile had it (section 2,
   2026-10-07). ros.env, arm_power and Power Switches all name that
   address, and a factory arm takes whatever the router hands it.
4. `sudo -n shutdown -h now` allowed: SHUT DOWN halts the arm's computer
   before cutting its plug (D-024). Elephant's image lets er run anything
   with sudo and no password (section 3); only if a new image does not,
   one sudoers line allowing that one command.

On the station computer it changes one thing: the arm's address loses the
old arm's SSH host key and gets the new one's, read over the login it
authenticated with its own key. Without that, ssh refuses the new arm.

WHAT IT ONLY CHECKS: Elephant's relay program, which the station imports on
the arm (~/pymycobot/demo/Server_280.py, scripts/jetson_relay.py); the
motor board answering on /dev/ttyTHS1, read only, after the port is ready
(section 13: nvgetty finished, the desktop's chmod done); and the USB
things on the arm's hub: each `host: jetson` camera in cameras.yaml at its
port path, the flashlight's board as flashlight.toml names it, and the
lidar. It compares the arm's software versions with the old arm's.

NOTHING IS COMMANDED TO MOVE. The only calls made to the motor board are
reads (MOTOR_CHECK below; test_new_arm_setup.py holds it to them).

STATUS (2026-12-01): written on the dev laptop and tested there against a
fake arm (src/arm_station/test/test_new_arm_setup.py). NOT YET RUN against
a real arm, old or new. The first run should be `--check` on the old arm,
with the station closed: it changes nothing, and every check should pass.
"""

import argparse
import concurrent.futures
import datetime
import getpass
import ipaddress
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time

REPO = Path(__file__).resolve().parents[1]
CAMERAS_YAML = REPO / 'src' / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'

ARM_USER = 'er'
DEFAULT_ARM_HOST = '192.168.50.2'
DEFAULT_RELAY_PORT = 9000
# The old arm's profile was a group member's, named for their laptop
# (docs/mycobot-hardware.md s2). The same name, so that doc stays true.
PROFILE_NAME = 'laptop-direct'
ARM_PREFIX = 24
# NVIDIA's MAC prefixes seen on Jetson boards. The old arm's was 3c:6d:66.
NVIDIA_OUIS = ('00:04:4b', '3c:6d:66', '48:b0:2d')
VNC_PORT = 5900
SUDOERS_FILE = '/etc/sudoers.d/orbital-reach-shutdown'
SUDOERS_LINE = ('er ALL=(root) NOPASSWD: /usr/sbin/shutdown -h now, '
                '/sbin/shutdown -h now\n')
# The station's own programs, by process name (CLAUDE.md: the names ps -C
# finds them by). Any of them running means the station is open.
STATION_PROCESSES = ('cartesian_teleop', 'arm_power', 'mycobot_bridge',
                     'arm_station', 'rviz2')

# The old arm, read 2026-09-30 (docs/mycobot-hardware.md s3 and s6).
OLD_ARM = {
    'os': 'Ubuntu 20.04.6 LTS',
    'python': '3.8.10',
    'pyserial': '3.4',
    'pymycobot': '4.0.4b5',
    'system_version': '7.3',
}
RELAY_ARGS = ('host', 'port', 'serial_num', 'baud')

# Seconds. Measured on the old arm (s13): plug on to ssh 46-49 s, to a usable
# serial port 79-89 s; a shutdown stopped ping in 12-13 s.
WAIT_ADDRESS_S = 90
WAIT_DOWN_S = 60
WAIT_UP_S = 240
WAIT_PORT_S = 180

STEPS = ('check this computer', 'find the arm', 'log in to the arm',
         'set up the arm', 'restart the arm', 'check the arm')


# --- the scripts that run on the arm ----------------------------------------
#
# The arm runs Python 3.8 (s3), and nothing here may be newer. Each is sent
# over ssh's stdin and runs from memory: nothing is copied onto the arm.
# python3 -B: importing Elephant's file must not leave a .pyc beside it.

# Read only. One key=value per line; bash's whole script is read before it
# runs (main), so no command inside it can swallow the rest from stdin.
FACTS = r"""
main() {
kv() { printf '%s=%s\n' "$1" "$2"; }
kv user "$(id -un)"
kv groups "$(id -nG)"
kv hostname "$(hostname)"
kv os "$(lsb_release -ds 2>/dev/null || echo unknown)"
py=/usr/bin/python3
kv python "$($py -c 'import sys; print(sys.version.split()[0])' 2>/dev/null)"
kv pyserial "$($py -B -c 'import serial; print(serial.VERSION)' 2>/dev/null)"
kv pymycobot "$($py -B -c 'import pymycobot; print(pymycobot.__version__)' 2>/dev/null)"
relay=$(cd /tmp && $py -B - 2>&1 <<'PY' | tail -n 1
import inspect, os, sys
d = os.path.expanduser('~/pymycobot/demo')
if not os.path.isfile(os.path.join(d, 'Server_280.py')):
    print('MISSING')
    sys.exit()
sys.path.insert(0, d)
from Server_280 import MycobotServer
print('ARGS ' + ','.join(inspect.signature(MycobotServer.__init__).parameters))
PY
)
kv relay "$relay"
if sudo -n true 2>/dev/null; then kv sudo_all yes; else kv sudo_all no; fi
if sudo -n -l shutdown -h now >/dev/null 2>&1; then kv sudo_shutdown yes
else kv sudo_shutdown no; fi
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
kv tty "$(stat -c %a /dev/ttyTHS1 2>/dev/null || echo missing)"
kv nvgetty "$(systemctl is-active nvgetty 2>/dev/null)"
if [ -f "$HOME/.config/autostart/config-tty.desktop" ]; then kv autostart yes
else kv autostart no; fi
kv autologin "$(sed -n 's/^AutomaticLogin *= *//p' /etc/gdm3/custom.conf 2>/dev/null | head -n 1)"
if ss -tlnH 2>/dev/null | grep -q ':@RELAY_PORT@ '; then kv relay_running yes
else kv relay_running no; fi
for f in /dev/serial/by-id/*; do [ -e "$f" ] && kv serial "${f##*/}"; done
for f in /dev/v4l/by-path/*; do [ -e "$f" ] && kv v4lpath "${f##*/} $(readlink -f "$f")"; done
for f in /dev/v4l/by-id/*; do [ -e "$f" ] && kv v4lid "${f##*/} $(readlink -f "$f")"; done
for f in /etc/ssh/ssh_host_*_key.pub; do [ -r "$f" ] && kv hostkey "$(cut -d' ' -f1,2 "$f")"; done
kv uptime "$(cut -d' ' -f1 /proc/uptime)"
}
main < /dev/null
"""

# The station's key, added once. A file that does not end in a newline
# would otherwise have the key joined onto its last line.
INSTALL_KEY = r"""
main() {
umask 077
mkdir -p "$HOME/.ssh"
f="$HOME/.ssh/authorized_keys"
touch "$f"
chmod 700 "$HOME/.ssh"
chmod 600 "$f"
if grep -qxF -- "$KEY" "$f"; then
  echo KEY_PRESENT
else
  if [ -s "$f" ] && [ -n "$(tail -c 1 "$f")" ]; then echo >> "$f"; fi
  printf '%s\n' "$KEY" >> "$f"
  echo KEY_ADDED
fi
}
main < /dev/null
"""

# Whether the motor board's port can be opened yet (s13).
PORT_READY = (
    'if systemctl is-active --quiet nvgetty; then echo getty; '
    'elif [ -r /dev/ttyTHS1 ] && [ -w /dev/ttyTHS1 ]; then echo ready; '
    'else echo locked; fi')

# Reads only, straight down the serial port, as scripts/mycobot_probe.py
# does on the arm. Every call it makes is in MOTOR_CALLS.
MOTOR_CALLS = ('is_power_on', 'get_system_version', 'get_atom_version',
               'get_error_information', 'get_angles', 'get_servo_voltages')
MOTOR_CHECK = r"""
import time
try:
    from pymycobot import MyCobot280 as Arm
except ImportError:
    from pymycobot.mycobot import MyCobot as Arm
mc = Arm('/dev/ttyTHS1', 1000000)
time.sleep(0.5)


def get(name):
    fn = getattr(mc, name, None)
    if fn is None:
        return 'absent'
    try:
        return fn()
    except Exception as exc:
        return 'error %s' % type(exc).__name__


for name in ('is_power_on', 'get_system_version', 'get_atom_version',
             'get_error_information'):
    print('%s=%r' % (name, get(name)))
for _ in range(3):
    print('get_angles=%r' % (get('get_angles'),))
    time.sleep(0.2)
print('get_servo_voltages=%r' % (get('get_servo_voltages'),))
"""


# --- pure helpers (the tests call these directly) ---------------------------

def read_ros_env(path, environ):
    """Return ros.env's settings with the environment winning, as station_env.sh does."""
    values = {}
    try:
        lines = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        lines = []
    for line in lines:
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
            values[key] = value
    for key in list(values):
        if key in environ:
            values[key] = environ[key]
    return values


def parse_kv(text):
    """Return {key: [values]} from key=value lines; other lines are ignored."""
    out = {}
    for line in text.splitlines():
        if '=' not in line:
            continue
        key, value = line.split('=', 1)
        if re.fullmatch(r'[a-z][a-z0-9_]*', key):
            out.setdefault(key, []).append(value)
    return out


def first(kv, key, default=''):
    """Return the first value of `key`, or `default`."""
    values = kv.get(key) or [default]
    return values[0]


def station_interfaces(ip_output):
    """Return [(device, IPv4Interface)] from `ip -o -4 addr show`."""
    found = []
    for line in ip_output.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[2] == 'inet':
            try:
                found.append((parts[1], ipaddress.IPv4Interface(parts[3])))
            except ValueError:
                continue
    return found


def arm_side(interfaces, arm_host):
    """
    Return (device, own address on the arm's network, networks to search).

    The networks are every one on that device no bigger than a /24, so the
    router's network, where a factory arm takes an address, is searched too.
    (None, None, []) when this computer has no address on the arm's network.
    """
    host = ipaddress.IPv4Address(arm_host)
    for dev, iface in interfaces:
        if host in iface.network and iface.ip != host:
            networks = []
            for other_dev, other in interfaces:
                if other_dev == dev and other.network.prefixlen >= 24 \
                        and other.network not in networks:
                    networks.append(other.network)
            return dev, iface.ip, networks
    return None, None, []


def looks_like_arm(mac, banner, vnc_open):
    """Return the reason this host looks like a myCobot's Jetson, or ''."""
    if mac and mac.lower()[:8] in NVIDIA_OUIS:
        return 'an NVIDIA computer'
    if vnc_open and 'Ubuntu' in (banner or ''):
        return 'Ubuntu with a remote desktop'
    return ''


def ethernet_profiles(kv):
    """Return the arm's wired NetworkManager profiles from its facts."""
    profiles = []
    for value in kv.get('profile', []):
        parts = value.split('|')
        if len(parts) != 6:
            continue
        uuid, name, method, addresses, ifname, device = parts
        profiles.append({
            'uuid': uuid, 'name': name, 'method': method,
            'addresses': [a.strip() for a in addresses.split(',') if a.strip()],
            'ifname': ifname, 'device': device})
    return profiles


def wired_device(kv, address):
    """Return the arm's device that holds `address`, or ''."""
    for value in kv.get('addr', []):
        parts = value.split()
        if len(parts) == 2 and parts[1].split('/')[0] == address:
            return parts[0]
    return ''


def address_plan(profiles, target):
    """
    Decide how the arm gets the fixed address `target` (e.g. 192.168.50.2/24).

    ('present', name) when a manual profile already holds it;
    ('modify', name) when a profile of ours exists without it;
    ('add', PROFILE_NAME) otherwise.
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
    settings = ('ipv4.method manual ipv4.addresses %s ipv6.method disabled '
                'connection.autoconnect yes connection.autoconnect-priority 100'
                % target)
    if action == 'add':
        make = 'nmcli connection add type ethernet ifname %s con-name %s %s' % (
            shlex.quote(ifname), shlex.quote(name), settings)
    elif action == 'modify':
        make = 'nmcli connection modify %s connection.interface-name %s %s' % (
            shlex.quote(name), shlex.quote(ifname), settings)
    else:
        raise ValueError('nothing to do for %r' % (plan,))
    return '%s && nmcli connection up %s' % (make, shlex.quote(name))


def detached(command):
    """
    Return `command` wrapped to run after the ssh session has ended.

    Moving the arm's address cuts the session that asked for it, so the
    change runs on its own, two seconds later, with nothing tied to ssh.
    """
    inner = 'sleep 2; %s' % command
    return 'setsid nohup sh -c %s </dev/null >/dev/null 2>&1 &' % shlex.quote(inner)


def as_root(command, with_password):
    """Return `command` run through sudo: -n, or -S reading the password from stdin."""
    sudo = "sudo -S -p ''" if with_password else 'sudo -n'
    return '%s sh -c %s' % (sudo, shlex.quote(command))


def sudoers_command():
    """Return the root command that installs SUDOERS_LINE, checked by visudo first."""
    return ('t=$(mktemp) && printf %s {line} > "$t" && visudo -cf "$t" >/dev/null '
            '&& install -m 0440 -o root -g root "$t" {path}; s=$?; rm -f "$t"; exit $s'
            ).format(line=shlex.quote(SUDOERS_LINE), path=SUDOERS_FILE)


def read_flashlight_toml(path):
    """Return flashlight.toml's settings, or {} when there is none."""
    try:
        import tomllib
        with open(path, 'rb') as handle:
            return tomllib.load(handle)
    except (OSError, ValueError, ImportError):
        return {}


def jetson_cameras(cameras_yaml):
    """Return [(id, label, port_path)] for every camera on the arm's computer."""
    import yaml
    with open(cameras_yaml, encoding='utf-8') as handle:
        data = yaml.safe_load(handle) or {}
    found = []
    for entry in data.get('cameras', []) or []:
        if entry.get('host') == 'jetson' and entry.get('source') == 'usb' \
                and entry.get('port_path'):
            found.append((entry['id'], entry.get('label', entry['id']),
                          entry['port_path']))
    return found


def strip_port(port_path):
    """Return the USB port chain in a by-path name, e.g. '2.3.2' from '...usb-0:2.3.2:1.0-...'."""
    match = re.search(r'usb-\d+:([\d.]+):', port_path)
    return match.group(1) if match else '?'


def usb_report(kv, cameras, flashlight):
    """
    Return [(status, text)] for the USB things the station expects on the arm.

    status is 'ok', 'fail' or 'info'. `cameras` is jetson_cameras(); a
    camera missing from its port is matched, when it can be, with a camera
    found in another port, by the name it gives itself.
    """
    report = []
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
    for _, label, port in cameras:
        if port in paths:
            report.append(('ok', '%s camera: found in its socket (USB port %s).'
                           % (label, strip_port(port))))
            continue
        text = ('%s camera: NOT FOUND in its socket (USB port %s). Check its cord '
                "is pushed into the right socket of the arm's USB strip."
                % (label, strip_port(port)))
        if strays:
            text += ' Cameras found in other sockets: %s.' % '; '.join(
                '%s in USB port %s' % (names.get(paths[p], 'a camera'), strip_port(p))
                for p in strays)
        report.append(('fail', text))
    serials = kv.get('serial', [])
    esp = [s for s in serials if s.startswith('usb-Silicon_Labs_CP2102_')]
    lidar = [s for s in serials if s.startswith('usb-Silicon_Labs_CP2102N_')]
    if flashlight.get('board') == 'jetson':
        device = str(flashlight.get('device', 'auto'))
        wanted = device.rsplit('/', 1)[-1]
        if device == 'auto':
            ok = len(esp) == 1
        else:
            ok = wanted in serials
        if ok:
            report.append(('ok', 'Flashlight and door board: found.'))
        else:
            report.append(('fail', 'Flashlight and door board: NOT FOUND. Check its '
                           "USB cord is in the arm's USB strip."))
    else:
        report.append(('info', 'Flashlight board: this station does not use one on '
                       'the arm (no board = "jetson" in flashlight.toml).'))
    if lidar:
        report.append(('ok', 'Lidar: found.'))
    else:
        report.append(('info', 'Lidar: not plugged in. That is fine unless the lidar '
                       'is the tool on the arm.'))
    return report


def parse_motor(text):
    """Return the motor check's answers as {call: value text}."""
    out = {}
    for line in text.splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            if key in MOTOR_CALLS:
                out.setdefault(key, []).append(value)
    return out


def angles_from(value):
    """Return six floats from a printed get_angles() answer, or None."""
    numbers = re.findall(r'-?\d+(?:\.\d+)?', value or '')
    if (value or '').startswith('[') and len(numbers) == 6:
        return [float(n) for n in numbers]
    return None


def version_notes(facts, motor):
    """Return [(status, text)] comparing the arm's software with the old arm's."""
    seen = {
        'os': first(facts, 'os'),
        'python': first(facts, 'python'),
        'pyserial': first(facts, 'pyserial'),
        'pymycobot': first(facts, 'pymycobot'),
        'system_version': (motor.get('get_system_version') or [''])[0],
    }
    names = {'os': 'Operating system', 'python': 'Python',
             'pyserial': 'pyserial', 'pymycobot': "pymycobot (Elephant's library)",
             'system_version': 'Motor board firmware'}
    notes = []
    for key, old in OLD_ARM.items():
        value = seen[key]
        if value == old:
            notes.append(('ok', '%s: %s, as on the old arm.' % (names[key], value)))
        else:
            notes.append(('warn', '%s: %s; the old arm had %s. Tell the team: the '
                          'station was tested with the old one.'
                          % (names[key], value or 'not found', old)))
    return notes


# --- running things ---------------------------------------------------------

class Shell:
    """Runs commands on this computer. The tests replace run()."""

    def run(self, argv, stdin=None, env=None, timeout=60):
        """Run argv and return the CompletedProcess, text, never raising on failure."""
        try:
            return subprocess.run(argv, input=stdin, env=env, timeout=timeout,
                                  capture_output=True, text=True)
        except subprocess.TimeoutExpired as exc:
            return subprocess.CompletedProcess(argv, 124, exc.stdout or '',
                                               'timed out after %s s' % timeout)
        except OSError as exc:
            return subprocess.CompletedProcess(argv, 127, '', str(exc))


class ArmLink:
    """
    ssh to the arm, with the host key trust and the login chosen per link.

    trust: 'scratch' (a throwaway known_hosts, new keys accepted), 'pinned'
    (only the keys read off the arm), 'station' (this computer's own ssh
    setup, as the station's programs use it). password: log in with it,
    once, before the station's key is on the arm.
    """

    def __init__(self, shell, host, workdir, trust='station', password=None,
                 pinned_keys=(), user=ARM_USER):
        self.shell = shell
        self.host = host
        self.user = user
        self.workdir = Path(workdir)
        self.trust = trust
        self.password = password
        self.pinned_keys = list(pinned_keys)

    def argv(self, remote):
        """Return the ssh command line for running `remote` on the arm."""
        argv = ['ssh', '-o', 'ConnectTimeout=8', '-o', 'ServerAliveInterval=5',
                '-o', 'ServerAliveCountMax=3']
        if self.trust == 'scratch':
            argv += ['-o', 'UserKnownHostsFile=%s' % (self.workdir / 'scratch_known_hosts'),
                     '-o', 'GlobalKnownHostsFile=/dev/null',
                     '-o', 'StrictHostKeyChecking=accept-new']
        elif self.trust == 'pinned':
            pinned = self.workdir / 'pinned_known_hosts'
            pinned.write_text(''.join('%s %s\n' % (self.host, k) for k in self.pinned_keys),
                              encoding='utf-8')
            argv += ['-o', 'UserKnownHostsFile=%s' % pinned,
                     '-o', 'GlobalKnownHostsFile=/dev/null',
                     '-o', 'StrictHostKeyChecking=yes']
        if self.password is None:
            argv += ['-o', 'BatchMode=yes']
        else:
            argv += ['-o', 'BatchMode=no', '-o', 'PubkeyAuthentication=no',
                     '-o', 'PreferredAuthentications=password,keyboard-interactive',
                     '-o', 'NumberOfPasswordPrompts=1']
        return argv + ['%s@%s' % (self.user, self.host), remote]

    def env(self):
        """Return the environment for ssh: an askpass helper when logging in by password."""
        if self.password is None:
            return None
        helper = self.workdir / 'askpass.sh'
        if not helper.exists():
            helper.write_text('#!/bin/sh\nprintf \'%s\\n\' "$NEW_ARM_SSH_PASSWORD"\n',
                              encoding='utf-8')
            helper.chmod(0o700)
        env = dict(os.environ)
        env.update(SSH_ASKPASS=str(helper), SSH_ASKPASS_REQUIRE='force',
                   NEW_ARM_SSH_PASSWORD=self.password)
        return env

    def run(self, remote, stdin=None, timeout=60):
        """Run `remote` on the arm."""
        return self.shell.run(self.argv(remote), stdin=stdin, env=self.env(),
                              timeout=timeout)


def tcp_open(host, port, timeout=0.6):
    """Return the first bytes a TCP port sends (b'' if none), or None when it is closed."""
    try:
        with socket.create_connection((str(host), port), timeout=timeout) as sock:
            sock.settimeout(1.5)
            try:
                return sock.recv(256)
            except OSError:
                return b''
    except OSError:
        return None


class Candidate:
    """A host on the network that answered ssh."""

    def __init__(self, ip, mac, banner, vnc):
        self.ip = str(ip)
        self.mac = mac
        self.banner = banner
        self.vnc = vnc
        self.reason = looks_like_arm(mac, banner, vnc)

    def __repr__(self):
        return 'Candidate(%s, %s, %r, vnc=%s)' % (self.ip, self.mac, self.banner, self.vnc)


def scan(shell, networks, skip):
    """Return a Candidate for every host on `networks` that answers ssh."""
    hosts = [h for net in networks for h in net.hosts() if str(h) not in skip]

    def probe(host):
        banner = tcp_open(host, 22)
        if banner is None:
            return None
        vnc = tcp_open(host, VNC_PORT) is not None
        neigh = shell.run(['ip', 'neigh', 'show', 'to', str(host)], timeout=5).stdout
        match = re.search(r'lladdr ([0-9a-f:]{17})', neigh)
        return Candidate(host, match.group(1) if match else '',
                         banner.decode('ascii', 'replace').strip(), vnc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        return [c for c in pool.map(probe, hosts) if c is not None]


# --- talking to the person --------------------------------------------------

class Ui:
    """Plain words on the terminal, and everything, plainer still, in the log."""

    MARKS = {'ok': ('[ OK ]', '32'), 'warn': ('[WARN]', '33'),
             'fail': ('[FAIL]', '31'), 'info': ('[ -- ]', '36')}

    def __init__(self, log_path, color, answers=None, steps=STEPS):
        self.log_path = log_path
        self.color = color
        self.answers = answers
        self.steps = steps
        self.failures = []
        self.warnings = []
        self.changes = []
        self._log = open(log_path, 'a', encoding='utf-8') if log_path else None

    def log(self, text):
        """Write `text` to the log only."""
        if self._log:
            self._log.write(text.rstrip('\n') + '\n')
            self._log.flush()

    def say(self, text=''):
        """Print `text` and log it."""
        print(text, flush=True)
        self.log(text)

    def step(self, number, title):
        """Start a numbered step."""
        self.say('')
        self.say('Step %d of %d: %s' % (number, len(self.steps), title))

    def mark(self, status, text):
        """Print one result line, coloured when on a terminal."""
        label, code = self.MARKS[status]
        if self.color:
            print('  \033[%sm%s\033[0m %s' % (code, label, text), flush=True)
        else:
            print('  %s %s' % (label, text), flush=True)
        self.log('  %s %s' % (label, text))
        if status == 'fail':
            self.failures.append(text)
        elif status == 'warn':
            self.warnings.append(text)

    def ok(self, text):
        """Report a thing that is as it should be."""
        self.mark('ok', text)

    def warn(self, text):
        """Report a thing to tell the team about, which does not stop the arm working."""
        self.mark('warn', text)

    def fail(self, text):
        """Report a thing that stops the arm working with the station."""
        self.mark('fail', text)

    def info(self, text):
        """Report a thing worth knowing."""
        self.mark('info', text)

    def changed(self, text):
        """Report a change made to the arm or to this computer."""
        self.changes.append(text)
        self.mark('ok', text + ' (done now)')

    def _input(self, prompt):
        if self.answers is not None:
            answer = self.answers.pop(0) if self.answers else ''
            self.log(prompt + answer)
            return answer
        answer = input(prompt)
        self.log(prompt + answer)
        return answer

    def yes(self, question, default=True):
        """Ask a yes/no question; Enter takes the default."""
        hint = '[Y/n]' if default else '[y/N]'
        while True:
            answer = self._input('  %s %s ' % (question, hint)).strip().lower()
            if not answer:
                return default
            if answer in ('y', 'yes'):
                return True
            if answer in ('n', 'no'):
                return False
            self.say('  Type y for yes or n for no.')

    def ask(self, prompt):
        """Ask for a line of text."""
        return self._input('  ' + prompt).strip()

    def password(self, prompt):
        """Ask for a password without showing it, and without logging it."""
        if self.answers is not None:
            return self.answers.pop(0) if self.answers else ''
        return getpass.getpass('  ' + prompt)

    def wait(self, what, seconds_so_far):
        """Show that a wait is still going."""
        line = '  ...%s (%d s)' % (what, seconds_so_far)
        if self.color:
            print('\r' + line + '   ', end='', flush=True)
        self.log(line)

    def end_wait(self):
        """Finish a line of waiting."""
        if self.color:
            print(flush=True)


# --- the steps --------------------------------------------------------------

class Setup:
    """One run: find the arm, set it up, check it."""

    def __init__(self, ui, shell, args, home, workdir, scanner=scan, clock=time,
                 tcp=None):
        self.ui = ui
        self.shell = shell
        self.args = args
        self.home = Path(home)
        self.workdir = Path(workdir)
        self.scanner = scanner
        self.clock = clock
        # Whether the arm's ssh port answers: None when it does not.
        self.tcp = tcp or (lambda host: tcp_open(host, 22))
        self.motor = {}
        self.env = read_ros_env(self.home / '.config' / 'arm_station' / 'ros.env',
                                os.environ)
        self.host = self.env.get('MYCOBOT_HOST') or DEFAULT_ARM_HOST
        self.relay_port = int(self.env.get('MYCOBOT_PORT') or DEFAULT_RELAY_PORT)
        self.password = None
        self.facts = {}
        self.host_keys = []

    # step 1
    def check_station(self):
        """Return False when this computer cannot do the job."""
        ui = self.ui
        ui.step(1, STEPS[0])
        running = self.shell.run(['ps', '-C', ','.join(STATION_PROCESSES),
                                  '-o', 'pid=,comm='], timeout=10).stdout.split('\n')
        running = [line.split()[1] for line in running if len(line.split()) == 2]
        if running:
            ui.fail('The station is still open (%s running). Close it with SHUT DOWN '
                    'first, then run this again.' % ', '.join(sorted(set(running))))
            return False
        ui.ok('The station is closed.')
        self.key = self.station_key()
        if self.key is None:
            return False
        interfaces = station_interfaces(
            self.shell.run(['ip', '-o', '-4', 'addr', 'show'], timeout=10).stdout)
        self.device, self.own_ip, self.networks = arm_side(interfaces, self.host)
        if self.device is None:
            network = ipaddress.IPv4Interface('%s/%d' % (self.host, ARM_PREFIX)).network
            ui.fail("This computer has no address on the arm's network (%s), so it "
                    'cannot reach the arm at %s. Its network is not set up as the '
                    'station needs: tell the team (docs/control-panel.md, "The panel\'s '
                    'cable").' % (network, self.host))
            return False
        ui.ok("This computer is on the arm's network: %s, on %s."
              % (self.own_ip, self.device))
        return True

    def station_key(self):
        """Return this computer's public key for the arm, making one if it has none."""
        config = self.shell.run(['ssh', '-G', '%s@%s' % (ARM_USER, self.host)],
                                timeout=10).stdout
        files = [os.path.expanduser(line.split(None, 1)[1])
                 for line in config.splitlines() if line.startswith('identityfile ')]
        for path in files:
            pub = Path(path + '.pub')
            if Path(path).exists() and pub.exists():
                self.ui.ok('This computer has its key for the arm (%s).' % pub)
                return pub.read_text(encoding='utf-8').strip()
        if self.args.check:
            self.ui.fail('This computer has no SSH key, so the station cannot reach the '
                         'arm. Run this without --check to make one.')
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
    def find_arm(self):
        """
        Find the arm: return (kind, address), or None to stop.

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
            ui.fail('No arm the station can log in to answers at %s. Is the arm switched '
                    'on (Power Switches), and has it had two minutes to start?' % self.host)
            return None
        if kind is None:
            return self.search_until_found()
        others = self.search()
        if others:
            ui.fail('Two arms are on the network: one at %s and one at %s. The old arm is '
                    'still connected. Switch it off and unplug its network cable, then '
                    'run this again.' % (self.host, ', '.join(c.ip for c in others)))
            return None
        ui.info('No other arm is on the network.')
        return ('ready' if kind == 'ready' else 'new', self.host)

    def search(self):
        """Return the hosts on the arm's networks, except its address, that look like arms."""
        self.ui.say("  Searching the trailer's network for an arm (%s)..."
                    % ', '.join(str(n) for n in self.networks))
        found = self.scanner(self.shell, self.networks, {str(self.own_ip), self.host})
        for c in found:
            self.ui.log('  ssh answers at %s, MAC %s, %r, VNC %s'
                        % (c.ip, c.mac or '?', c.banner, c.vnc))
        return [c for c in found if c.reason]

    def search_until_found(self):
        """Search until one new arm is found, or the person stops."""
        ui = self.ui
        while True:
            arms = self.search()
            if len(arms) == 1:
                arm = arms[0]
                ui.ok('Found a new arm at %s (%s, network card %s).'
                      % (arm.ip, arm.reason, arm.mac or 'unknown'))
                return ('new', arm.ip)
            if len(arms) > 1:
                ui.say('  More than one computer looks like an arm:')
                for i, arm in enumerate(arms, 1):
                    ui.say('    %d. %s (%s, %s)' % (i, arm.ip, arm.reason, arm.mac))
                choice = ui.ask('Type the number of the new arm, then press Enter: ')
                if choice.isdigit() and 1 <= int(choice) <= len(arms):
                    return ('new', arms[int(choice) - 1].ip)
                ui.fail('No arm was chosen.')
                return None
            ui.warn('No new arm found on the network.')
            ui.say("  Check that: the arm's power cord is in its smart plug, and the plug "
                   "is ON (Power Switches); the arm's own power button is pushed in; its "
                   'network cable goes to the router; and it has had two minutes to start.')
            if not ui.yes('Search again?'):
                typed = ui.ask("If you know the arm's address, type it (or just press "
                               'Enter to stop): ')
                if not typed:
                    ui.fail('The new arm was not found.')
                    return None
                kind = self.classify(typed)
                return (kind, typed) if kind else None

    def classify(self, address):
        """Return 'ready' if this computer's key opens the arm at `address`, 'new' if not."""
        probe = ArmLink(self.shell, address, self.workdir, trust='scratch').run(
            'true', timeout=20)
        if probe.returncode == 0:
            self.ui.ok("The arm at %s already has this computer's key." % address)
            return 'ready'
        if 'Permission denied' in probe.stderr:
            self.ui.info("The arm at %s does not have this computer's key yet." % address)
            return 'new'
        self.ui.fail('Nothing answers ssh at %s: %s'
                     % (address, last_line(probe.stderr) or 'no answer'))
        return None

    # step 3
    def log_in(self, address):
        """Put this computer's key on the arm with its password. False if it did not."""
        ui = self.ui
        ui.step(3, STEPS[2])
        ui.say("  Type the arm's password, then press Enter. It is the password of the")
        ui.say('  arm\'s user "er", from Elephant Robotics\' instructions that came with')
        ui.say('  the arm (the engineering notes have it too). Nothing shows as you type.')
        for _ in range(3):
            password = self.ui.password('Password: ')
            link = ArmLink(self.shell, address, self.workdir, trust='scratch',
                           password=password)
            done = link.run('KEY=%s bash -s' % shlex.quote(self.key),
                            stdin=INSTALL_KEY,
                            timeout=40)
            if done.returncode == 0 and 'KEY_' in done.stdout:
                self.password = password
                if 'KEY_ADDED' in done.stdout:
                    ui.changed("Logged in. This computer's key is now on the arm")
                else:
                    ui.ok("Logged in. This computer's key was already on the arm.")
                check = ArmLink(self.shell, address, self.workdir, trust='scratch').run(
                    'true', timeout=20)
                if check.returncode != 0:
                    ui.fail('The key went on, but logging in with it failed: %s'
                            % check.stderr.strip())
                    return False
                return True
            if 'Permission denied' in done.stderr:
                ui.say('  That password did not work. Try again.')
                continue
            ui.fail('Could not log in to the arm at %s: %s' % (address, done.stderr.strip()))
            return False
        ui.fail("The password did not work three times. Find the arm's password, then "
                'run this again.')
        return False

    def read_facts(self, link):
        """Read the arm's facts (read only). False if it would not answer."""
        script = FACTS.replace('@RELAY_PORT@', str(self.relay_port))
        done = link.run('bash -s', stdin=script, timeout=60)
        self.ui.log('--- facts from %s ---\n%s\n--- end ---' % (link.host, done.stdout))
        if done.returncode != 0 or 'user=' not in done.stdout:
            self.ui.fail('The arm did not answer a read: %s' % done.stderr.strip())
            return False
        self.facts = parse_kv(done.stdout)
        self.host_keys = self.facts.get('hostkey', [])
        return True

    def sudo(self, link, command, timeout=60):
        """Run `command` as root on the arm, with the password when sudo needs one."""
        need_password = first(self.facts, 'sudo_all') != 'yes'
        if need_password and self.password is None:
            self.password = self.ui.password('The arm asks for its password for this. '
                                             'Password: ')
        stdin = (self.password + '\n') if need_password else None
        return link.run(as_root(command, need_password), stdin=stdin, timeout=timeout)

    # step 4
    def set_up(self, address):
        """Make the arm what the station needs. Return the address it ends at, or None."""
        ui = self.ui
        ui.step(4, STEPS[3])
        link = ArmLink(self.shell, address, self.workdir, trust='scratch')
        if not self.read_facts(link):
            return None
        if first(self.facts, 'relay_running') == 'yes':
            ui.fail("Something on the arm already holds the station's relay port (%d). "
                    'Close the station, then run this again.' % self.relay_port)
            return None
        ui.info('The arm: %s, %s.' % (first(self.facts, 'hostname'), first(self.facts, 'os')))
        if self.args.check:
            self.report_setup(address)
            return address
        groups = first(self.facts, 'groups').split()
        if 'dialout' in groups:
            ui.ok("The arm's user can open its USB devices (dialout).")
        else:
            done = self.sudo(link, 'usermod -aG dialout %s' % ARM_USER)
            if done.returncode == 0:
                ui.changed("The arm's user can now open its USB devices (dialout)")
            else:
                ui.fail("Could not add the arm's user to dialout: %s" % done.stderr.strip())
        if first(self.facts, 'sudo_shutdown') == 'yes':
            ui.ok("The station can shut the arm's computer down.")
        else:
            done = self.sudo(link, sudoers_command())
            if done.returncode == 0:
                ui.changed("The station can now shut the arm's computer down (%s)"
                           % SUDOERS_FILE)
            else:
                ui.fail('Could not let the station shut the arm down: %s'
                        % done.stderr.strip())
        target = '%s/%d' % (self.host, ARM_PREFIX)
        plan = address_plan(ethernet_profiles(self.facts), target)
        if plan[0] == 'present' and address == self.host:
            ui.ok('The arm keeps its fixed address %s (profile "%s").'
                  % (self.host, plan[1]))
        else:
            address = self.move_address(link, address, plan, target)
            if address is None:
                return None
        self.trust_on_station(address)
        return address

    def report_setup(self, address):
        """--check: say which of the set-up items the arm has, changing nothing."""
        ui = self.ui
        if 'dialout' in first(self.facts, 'groups').split():
            ui.ok("The arm's user can open its USB devices (dialout).")
        else:
            ui.fail("The arm's user is not in dialout. Run this without --check.")
        if first(self.facts, 'sudo_shutdown') == 'yes':
            ui.ok("The station can shut the arm's computer down.")
        else:
            ui.fail("The station cannot shut the arm's computer down. Run this without "
                    '--check.')
        plan = address_plan(ethernet_profiles(self.facts), '%s/%d' % (self.host, ARM_PREFIX))
        if plan[0] == 'present':
            ui.ok('The arm has its fixed address %s (profile "%s").' % (self.host, plan[1]))
        else:
            ui.fail('The arm has no saved profile for %s, so after a restart it may not '
                    'be there. Run this without --check.' % self.host)
        station = ArmLink(self.shell, address, self.workdir, trust='station').run(
            'true', timeout=20)
        if station.returncode == 0:
            ui.ok('This computer logs in to the arm as the station does.')
        else:
            ui.fail("The station's own login to the arm fails (%s). Run this without "
                    '--check.' % last_line(station.stderr))

    def move_address(self, link, address, plan, target):
        """Give the arm its fixed address and find it there. Return it, or None."""
        ui = self.ui
        ifname = wired_device(self.facts, address) or 'eth0'
        if plan[0] == 'present':
            # A manual profile holds the address, but the arm answered on
            # another one: it is not up. Bring it up.
            command = 'nmcli connection up %s' % shlex.quote(plan[1])
        else:
            command = nm_command(plan, ifname, target)
        ui.say('  Moving the arm to its fixed address %s. The connection drops while it '
               'moves.' % self.host)
        done = self.sudo(link, detached(command), timeout=30)
        ui.log('  sudo %s -> %d %s' % (command, done.returncode, done.stderr.strip()))
        if done.returncode != 0:
            ui.fail('The arm refused the address change: %s' % done.stderr.strip())
            return None
        pinned = ArmLink(self.shell, self.host, self.workdir, trust='pinned',
                         pinned_keys=self.host_keys)
        start = self.clock.monotonic()
        while self.clock.monotonic() - start < WAIT_ADDRESS_S:
            if pinned.run('true', timeout=15).returncode == 0:
                ui.end_wait()
                ui.changed('The arm now answers at its fixed address %s' % self.host)
                return self.host
            ui.wait('waiting for the arm at %s' % self.host, self.clock.monotonic() - start)
            self.clock.sleep(3)
        ui.end_wait()
        ui.fail('The arm did not come back at %s. Switch it off and on with Power '
                'Switches, wait two minutes, and run this again: it looks at both '
                'addresses.' % self.host)
        return None

    def trust_on_station(self, address):
        """Make this computer's own ssh accept the arm's host key at `address`."""
        ui = self.ui
        station = ArmLink(self.shell, address, self.workdir, trust='station')
        test = station.run('true', timeout=20)
        if test.returncode == 0:
            ui.ok("This computer already trusts the arm's identity.")
            return True
        if 'Host key verification failed' not in test.stderr \
                and 'REMOTE HOST IDENTIFICATION HAS CHANGED' not in test.stderr:
            ui.fail('This computer cannot log in to the arm as the station does: %s'
                    % test.stderr.strip())
            return False
        config = self.shell.run(['ssh', '-G', '%s@%s' % (ARM_USER, address)],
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
            ui.changed("This computer now trusts the new arm (the old arm's key for %s "
                       'was removed from %s)' % (address, known))
            return True
        ui.fail('This computer still cannot log in to the arm: %s' % again.stderr.strip())
        return False

    # step 5
    def restart(self, address):
        """Restart the arm and wait for it to come back by itself. False if it did not."""
        ui = self.ui
        ui.step(5, STEPS[4])
        if self.args.check or self.args.no_restart:
            ui.info('Skipped.')
            return True
        ui.say("  The arm's computer is restarted once, to prove it comes back at its")
        ui.say('  address by itself, as it must every morning. About three minutes.')
        if not ui.yes('Restart the arm now? Nothing on it moves.'):
            ui.info('Skipped: restart it before the station uses it, to be sure.')
            return True
        link = ArmLink(self.shell, address, self.workdir, trust='station')
        asked = self.clock.monotonic()
        done = self.sudo(link, detached('shutdown -r now'), timeout=30)
        if done.returncode != 0:
            ui.fail('The arm refused to restart: %s' % last_line(done.stderr))
            return False
        start = self.clock.monotonic()
        while self.clock.monotonic() - start < WAIT_DOWN_S:
            if self.tcp(address) is None:
                break
            ui.wait('waiting for the arm to stop', self.clock.monotonic() - start)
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
                    ui.fail('The arm answers at %s but has been up %.0f s: it did not '
                            'restart.' % (address, uptime))
                    return False
                ui.ok('The arm restarted and came back at %s by itself.' % address)
                return True
            ui.wait('waiting for the arm to start', self.clock.monotonic() - start)
            self.clock.sleep(5)
        ui.end_wait()
        ui.fail('The arm did not come back at %s within %d s of restarting. Check its '
                'plug is on, then run this again.' % (address, WAIT_UP_S))
        return False

    # step 6
    def check(self, address):
        """Read the arm and its USB things, changing nothing."""
        ui = self.ui
        ui.step(6, STEPS[5])
        link = ArmLink(self.shell, address, self.workdir, trust='station')
        if not self.read_facts(link):
            return
        relay = first(self.facts, 'relay')
        if relay.startswith('ARGS ') and all(
                a in relay[5:].split(',') for a in RELAY_ARGS):
            ui.ok("Elephant's relay program, which the station uses, is on the arm.")
        elif relay == 'MISSING':
            ui.fail("Elephant's relay program (~/pymycobot/demo/Server_280.py) is not on "
                    'this arm, so the station cannot drive it. Tell the team: '
                    'docs/mycobot-hardware.md section 15.')
        else:
            ui.fail("Elephant's relay program on this arm is not the one the station "
                    'knows (%s). Tell the team: docs/mycobot-hardware.md section 15.'
                    % (relay or 'no answer'))
        if self.wait_for_port(link):
            self.check_motors(link)
        for status, text in version_notes(self.facts, getattr(self, 'motor', {})):
            ui.mark(status, text)
        flashlight = read_flashlight_toml(
            self.home / '.config' / 'arm_station' / 'flashlight.toml')
        try:
            cameras = jetson_cameras(CAMERAS_YAML)
        except (OSError, ImportError) as exc:
            ui.warn("Could not read the cameras' list (%s): %s" % (CAMERAS_YAML, exc))
            cameras = []
        for status, text in usb_report(self.facts, cameras, flashlight):
            ui.mark(status, text)

    def wait_for_port(self, link):
        """Wait until the motor board's port can be opened. False if it never could."""
        ui = self.ui
        start = self.clock.monotonic()
        state = ''
        while self.clock.monotonic() - start < WAIT_PORT_S:
            state = link.run(PORT_READY, timeout=15).stdout.strip()
            if state == 'ready':
                ui.end_wait()
                return True
            ui.wait('waiting for the arm to finish starting (%s)' % (state or 'no answer'),
                    self.clock.monotonic() - start)
            self.clock.sleep(5)
        ui.end_wait()
        if state == 'locked':
            ui.fail("The arm's motor port stayed locked. Its desktop unlocks it when it "
                    'logs in by itself; tell the team (docs/mycobot-hardware.md s13).')
        else:
            ui.fail("The arm's motor port was never ready (%s)." % (state or 'no answer'))
        return False

    def check_motors(self, link):
        """Read the motor board through its own port. Reads only."""
        ui = self.ui
        done = link.run('/usr/bin/python3 -B -', stdin=MOTOR_CHECK, timeout=60)
        ui.log('--- motor check ---\n%s\n%s\n--- end ---' % (done.stdout, done.stderr))
        self.motor = parse_motor(done.stdout)
        angles = [angles_from(v) for v in self.motor.get('get_angles', [])]
        angles = [a for a in angles if a]
        if angles:
            ui.ok('The motors answer. Joint angles: %s degrees.'
                  % ', '.join('%.1f' % a for a in angles[-1]))
        else:
            ui.fail('The motors did not answer (%s). Is the arm stiff? If it is floppy, '
                    'see the manual\'s "Floppy Arm".'
                    % (done.stderr.strip().splitlines()[-1:] or 'no answer'))
        power = (self.motor.get('is_power_on') or [''])[0]
        if power not in ('1', ''):
            ui.warn('The motor board says its power is off (is_power_on %s).' % power)
        volts = re.findall(r'-?\d+(?:\.\d+)?',
                           (self.motor.get('get_servo_voltages') or [''])[0])
        if len(volts) == 6:
            ui.info('Motor voltages: %s V (the old arm: about 12 for joints 1-3, about 7 '
                    'for 4-6).' % ', '.join(volts))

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
            ui.say('READY: the station can use the arm at %s.' % address)
            ui.say("Next: open the station and switch to the real arm, as the manual's")
            ui.say('"Arm Replacement" page says, and watch its first moves with a hand')
            ui.say('near STOP.')
        if ui.warnings:
            ui.say('To tell the team (the arm can still be used):')
            for text in ui.warnings:
                ui.say('  - ' + text)
        if ui.log_path:
            ui.say('A record of this run is in %s' % ui.log_path)
        ui.say('=' * 64)

    def run(self):
        """Do the whole job. Return the exit status: 0 ready, 1 problems, 2 stopped early."""
        ui = self.ui
        ui.say('Set up a new robot arm for the station')
        ui.say("This finds the arm on the trailer's network, puts on it what the station")
        ui.say('needs, and checks it. Nothing on the arm moves.')
        if self.args.check:
            ui.say('(--check: nothing is changed, on the arm or on this computer.)')
        if not self.check_station():
            self.summary(None)
            return 2
        found = self.find_arm()
        if not found:
            self.summary(None)
            return 2
        kind, address = found
        if kind == 'new':
            if self.args.check:
                ui.fail('The arm at %s is not set up for the station yet: run this without '
                        '--check.' % address)
                self.summary(None)
                return 2
            if not self.args.yes and not ui.yes(
                    'Set up the arm at %s for the station?' % address):
                ui.info('Stopped before changing anything.')
                self.summary(None)
                return 2
            if not self.log_in(address):
                self.summary(None)
                return 2
        else:
            ui.step(3, STEPS[2])
            ui.ok("Nothing to do: this computer's key already opens the arm.")
        address = self.set_up(address)
        if address is None:
            self.summary(None)
            return 2
        if not ui.failures:
            self.restart(address)
        self.check(address)
        self.summary(address)
        return 1 if ui.failures else 0


def last_line(text):
    """Return the last non-empty line of `text`, or ''."""
    lines = [line for line in (text or '').splitlines() if line.strip()]
    return lines[-1].strip() if lines else ''


def main(argv=None):
    """Parse the arguments and run."""
    parser = argparse.ArgumentParser(
        description='Set up a replacement robot arm for the station, and check it. '
                    'Run it on the station computer, with the station closed.')
    parser.add_argument('--check', action='store_true',
                        help="only check the arm at the station's address; change nothing")
    parser.add_argument('--address', help="the new arm's address, if known; skips the search")
    parser.add_argument('--no-restart', action='store_true',
                        help='do not restart the arm to test that it comes back')
    parser.add_argument('--yes', action='store_true',
                        help='do not ask before setting the arm up')
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        sys.exit("Run this as the station's own user, not with sudo.")
    for tool in ('ssh', 'ssh-keygen', 'ip', 'ps'):
        if shutil.which(tool) is None:
            sys.exit('This computer has no %s, which this needs.' % tool)
    home = Path.home()
    logs = home / '.local' / 'share' / 'arm_station' / 'new_arm_setup'
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / ('%s.log' % datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S'))
    ui = Ui(log_path, sys.stdout.isatty())
    ui.log('new_arm_setup.py %s, from %s' % (' '.join(argv or sys.argv[1:]), REPO))
    with tempfile.TemporaryDirectory(prefix='new_arm_setup_') as workdir:
        try:
            return Setup(ui, Shell(), args, home, workdir).run()
        except KeyboardInterrupt:
            ui.say('')
            ui.say('Stopped. Run it again to carry on: what is done is skipped.')
            return 2


if __name__ == '__main__':
    sys.exit(main())
