#!/usr/bin/env python3
"""
Replace the station computer: make its restore kit, and set up a new one.

Run on the station computer itself, in a terminal on its desktop, as its own
user (not with sudo). Three uses:

    ~/arm_ws/scripts/new_station_setup.py --kit     # on the WORKING station:
                                                    # the locked restore kit
    ~/arm_ws/scripts/new_station_setup.py           # at the exhibit, on the new
                                                    # (or moved) station computer
    ~/arm_ws/scripts/new_station_setup.py --check   # look only; change nothing

THE KIT (D-087). One file, station-kit-<date>.gpg, written to a USB stick:
the station's code (a git bundle), its settings (~/.config/arm_station), its
missions, tagged objects and music (~/.local/share/arm_station), chip-tool's
pairing with the three smart plugs, its SSH keys and the host keys it knows,
its screens' layout, and station_restore.sh. Locked with gpg (AES-256) and a
passphrase, because whoever has the pairing switches the plugs, and whoever
has the key logs in to the arm (remote-power.md s15). It is kept as a release
file of the private orbital-reach/passwords repository, beside its passphrase,
never on the public manual (D-087, amended 2026-12-08).

A NEW DISK starts with Ubuntu Desktop 24.04, the user orbitalreach, and the
kit, somewhere with internet: the manual's paste decrypts it and runs
station_restore.sh, which installs and restores everything that needs the
internet. Then this program, at the exhibit. An OLD DISK moved into a new
computer needs only this program.

AT THE EXHIBIT it checks this computer, gives its two network ports their
profiles (the router's cable on the USB adapter, the control panel's on the
built-in port: control-panel.md, "The panel's cable"), tells the panel's
computer this one's network address for Wake-on-LAN, puts back the icons and
the automatic login, reads the three plugs, and reaches the other computers.
Every change is made only when missing; a second run changes nothing.

The engineering notes: docs/station-computer-replacement.md.

STATUS (2026-12-08): rehearsed on the dev laptop against stand-ins only
(src/arm_station/test/test_new_station_setup.py). NOT YET RUN on the station
computer.
"""

import argparse
import datetime
import io
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import new_arm_setup as common  # noqa: E402
import new_camera_pi_setup as cam  # noqa: E402

REPO = HERE.parent
RESTORE_SCRIPT = HERE / 'station_restore.sh'
PANEL_UNIT_IN_CODE = HERE / 'panel-sender.service'

STATION_USER = 'orbitalreach'
# The router's cable, on the USB adapter, and the panel's, on the built-in
# port (control-panel.md, "The panel's cable"). archer_on_eno1.sh names both
# profiles, so the names stay.
ROUTER_PROFILE = 'Wired connection 1'
ROUTER_ADDRESSES = ('192.168.0.220/24', '192.168.50.220/24')
PANEL_PROFILE = 'panel-direct'
PANEL_HOST = '192.168.0.73'
PANEL_USER = 'pi'
PANEL_ADDRESS = '192.168.0.221/32'
PANEL_ROUTE = '192.168.0.73/32'
PANEL_UNIT = '/etc/systemd/system/panel-sender.service'
PROFILE_PRIORITY = 10
GDM_CONF = '/etc/gdm3/custom.conf'

KIT_PREFIX = 'station-kit-'
KIT_TOP = 'station-kit'
MIN_PASSPHRASE = 12
PASSPHRASE_LETTERS = 'abcdefghjkmnpqrstuvwxyz23456789'
# What the kit carries, relative to the home folder. The set-up programs'
# own records are left out: they say what happened to the old computer.
KIT_FOLDERS = ('.config/arm_station', '.local/share/arm_station',
               'snap/chip-tool/common', '.ssh')
KIT_FILES = ('.config/monitors.xml',)
SKIP_DATA = ('new_arm_setup', 'new_camera_pi_setup', 'new_station_setup')
SSH_KEEP = re.compile(r'id_[A-Za-z0-9_]+(\.pub)?|known_hosts|config|authorized_keys')

STEPS = ('check this computer', 'its network ports', "the control panel's wake-up call",
         'its icons and its login', 'the smart plugs', 'the other computers')


# --- the kit ---------------------------------------------------------------------

def kit_files(home):
    """Return the home-relative paths of every file the kit carries, sorted."""
    home = Path(home)
    found = []
    for folder in KIT_FOLDERS:
        base = home / folder
        if not base.is_dir():
            continue
        for path in base.rglob('*'):
            if path.is_symlink() or not path.is_file() or path.name.endswith('.tmp'):
                continue
            rel = path.relative_to(base)
            if folder == '.local/share/arm_station' and rel.parts[0] in SKIP_DATA:
                continue
            if folder == 'snap/chip-tool/common' and not (
                    rel.parts[0] == 'paa-root-certs'
                    or (len(rel.parts) == 1 and rel.name.startswith('chip_tool_'))):
                continue
            if folder == '.ssh' and not (len(rel.parts) == 1 and SSH_KEEP.fullmatch(rel.name)):
                continue
            found.append(str(path.relative_to(home)))
    for name in KIT_FILES:
        if (home / name).is_file():
            found.append(name)
    # The boards' git-ignored secrets.yaml (Wi-Fi and passwords): the code's
    # bundle cannot carry them, and the lights node and the plug pairing read
    # them (lights.toml's `secrets`, new_plug_setup.py).
    try:
        repo = REPO.resolve().relative_to(home.resolve())
    except ValueError:
        repo = None
    if repo is not None:
        for path in (home / repo / 'firmware').glob('*/secrets.yaml'):
            if path.is_file() and not path.is_symlink():
                found.append(str(path.relative_to(home)))
    return sorted(found)


def kit_folders(files):
    """Return every folder above the kit's files, parents first."""
    found = set()
    for rel in files:
        parts = Path(rel).parts[:-1]
        found.update(str(Path(*parts[:n])) for n in range(1, len(parts) + 1))
    return sorted(found, key=lambda f: (f.count('/'), f))


def make_passphrase():
    """Return a passphrase of five groups of four, with no letters that look alike."""
    return '-'.join(''.join(secrets.choice(PASSPHRASE_LETTERS) for _ in range(4))
                    for _ in range(5))


def ask_passphrase(ui):
    """Return the kit's passphrase, typed twice, or a new one; None if they differ."""
    ui.say('  The kit is locked with a passphrase. If a kit was made before, type the')
    ui.say('  same one (it is kept with the passwords). Or just press Enter, and this')
    ui.say('  makes one for you.')
    first = ui.password('Passphrase: ')
    if not first:
        return make_passphrase(), True
    if len(first) < MIN_PASSPHRASE:
        ui.fail('That passphrase is shorter than %d characters. Run this again, and type a '
                'longer one, or press Enter for one made for you.' % MIN_PASSPHRASE)
        return None, False
    if ui.password('The same again: ') != first:
        ui.fail('The two passphrases differ. Run this again.')
        return None, False
    return first, False


def gpg(shell, gnupg_home, passphrase, args, timeout=900):
    """Run gpg with the passphrase on its stdin and no agent cache, in a home of its own."""
    env = dict(os.environ, GNUPGHOME=str(gnupg_home))
    return shell.run(['gpg', '--batch', '--yes', '--no-symkey-cache', '--pinentry-mode',
                      'loopback', '--passphrase-fd', '0'] + args,
                     stdin=passphrase + '\n', env=env, timeout=timeout)


def built_in_port(devices):
    """Return the built-in Ethernet port from [(name, type)]: not a USB adapter's enx name."""
    ports = [name for name, kind in devices if kind == 'ethernet' and not name.startswith('enx')]
    return ('eno1' if 'eno1' in ports else ports[0]) if ports else None


def ethernet_devices(shell):
    """Return [(name, type)] from NetworkManager."""
    out = shell.run(['nmcli', '-t', '-f', 'DEVICE,TYPE', 'device', 'status'], timeout=15).stdout
    return [tuple(line.split(':', 1)) for line in out.splitlines() if line.count(':') == 1]


def port_mac(shell, port):
    """Return a network port's MAC address, lower case, or ''."""
    if not port:
        return ''
    out = shell.run(['cat', '/sys/class/net/%s/address' % port], timeout=5).stdout.strip()
    return out.lower() if re.fullmatch(r'[0-9a-fA-F:]{17}', out) else ''


def make_kit(ui, shell, args, home, workdir, mounts='/proc/mounts', user=None):
    """Write the locked restore kit onto a USB stick (or args.kit). Return the exit status."""
    ui.say("Make the station computer's restore kit")
    home = Path(home)
    running = running_station(shell)
    if running:
        ui.fail('The station is still open (%s running). Close it with SHUT DOWN first, so '
                'no mission is half saved, then run this again.' % ', '.join(running))
        return 2
    if shutil.which('gpg') is None and not args.gpg_ok:
        ui.fail('This computer has no gpg, which locks the kit. Tell the team.')
        return 2
    target = cam.choose_stick(ui, args.kit, home, mounts, user)
    if target is None:
        return 2
    git = ['git', '-C', str(REPO)]
    commit = shell.run(git + ['rev-parse', 'HEAD'], timeout=10).stdout.strip()
    branch = shell.run(git + ['rev-parse', '--abbrev-ref', 'HEAD'], timeout=10).stdout.strip()
    origin = shell.run(git + ['remote', 'get-url', 'origin'], timeout=10).stdout.strip()
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        ui.fail("Could not read this computer's copy of the station's code (%s)." % REPO)
        return 2
    dirty = shell.run(git + ['status', '--porcelain', '--untracked-files=no'],
                      timeout=30).stdout.strip()
    if dirty:
        ui.warn("This computer's copy of the code has changes that are not committed. The "
                'kit carries the last commit, %s, without them.' % commit[:7])
    files = kit_files(home)
    for needed, what in (('.config/arm_station/ros.env', "the station's ROS settings"),):
        if needed not in files:
            ui.fail('This computer has no %s (%s). Tell the team.' % (what, needed))
            return 2
    pairing = [f for f in files if f.startswith('snap/chip-tool/common/chip_tool_')]
    keys = [f for f in files if re.fullmatch(r'\.ssh/id_[A-Za-z0-9_]+', f)]
    if not pairing:
        ui.warn('This computer has no pairing with the smart plugs to carry: a computer '
                'restored from this kit must pair them again.')
    if not keys:
        ui.warn('This computer has no SSH key to carry: a computer restored from this kit '
                "needs each other computer's password once.")
    passphrase, made = ask_passphrase(ui)
    if passphrase is None:
        return 2

    work = Path(workdir)
    gnupg_home = work / 'gnupg'
    gnupg_home.mkdir(mode=0o700)
    bundle = work / 'arm_ws.bundle'
    refs = ['HEAD'] + ([branch] if branch and branch != 'HEAD' else [])
    ui.say("  Packing the station's code...")
    done = shell.run(git + ['bundle', 'create', str(bundle)] + refs, timeout=900)
    check = shell.run(git + ['bundle', 'verify', str(bundle)], timeout=600)
    if done.returncode != 0 or check.returncode != 0:
        ui.fail("Could not pack the station's code: %s"
                % common.last_line(done.stderr or check.stderr))
        return 2
    devices = ethernet_devices(shell)
    stamp = datetime.datetime.now()
    settings = {
        'KIT_USER': os.environ.get('USER') or home.name,
        'BRANCH': branch if branch and branch != 'HEAD' else 'main',
        'STATION_COMMIT': commit,
        'ORIGIN_URL': origin,
        'MADE': stamp.strftime('%Y-%m-%d %H:%M'),
        'MADE_ON': shell.run(['hostname'], timeout=5).stdout.strip(),
        'OLD_PANEL_PORT_MAC': port_mac(shell, built_in_port(devices)),
    }
    readme = (
        "The robot arm exhibit's station computer, packed on %s by\n"
        'scripts/new_station_setup.py --kit, from code %s.\n\n'
        "To restore it onto a new computer's disk, follow the teachers' manual,\n"
        '"Station Computer Replacement". It holds the keys to the smart plugs and\n'
        'to the other computers: keep it where the passwords are kept.\n'
        % (settings['MADE'], commit[:7]))
    members = {
        KIT_TOP + '/settings.env': ''.join('%s=%s\n' % (k, shlex.quote(v))
                                           for k, v in settings.items()).encode(),
        KIT_TOP + '/README.txt': readme.encode(),
    }
    tar_path = work / 'kit.tar.gz'
    ui.say('  Packing its settings, missions and keys (%d files)...' % len(files))
    with tarfile.open(tar_path, 'w:gz') as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = int(stamp.timestamp())
            tar.addfile(info, io.BytesIO(data))
        tar.add(str(bundle), KIT_TOP + '/arm_ws.bundle')
        tar.add(str(RESTORE_SCRIPT), KIT_TOP + '/station_restore.sh')
        # Each folder first, with its own mode: without its entry, tar makes
        # .ssh (700 here) as 755 when the kit is unpacked.
        for folder in kit_folders(files):
            tar.add(str(home / folder), KIT_TOP + '/home/' + folder, recursive=False)
        for rel in files:
            tar.add(str(home / rel), KIT_TOP + '/home/' + rel)
    wanted = sorted(list(members) + [KIT_TOP + '/arm_ws.bundle', KIT_TOP + '/station_restore.sh']
                    + [KIT_TOP + '/home/' + rel for rel in files])
    size = tar_path.stat().st_size
    free = shutil.disk_usage(target).free
    if free < size + 50 * 1024 * 1024:
        ui.fail('The stick has %d MB free, and the kit needs %d MB. Use a bigger stick.'
                % (free // 2**20, size // 2**20 + 50))
        return 2
    final = target / ('%s%s.gpg' % (KIT_PREFIX, stamp.strftime('%Y-%m-%d-%H%M')))
    partial = final.with_name(final.name + '.part')
    ui.say('  Locking it...')
    done = gpg(shell, gnupg_home, passphrase, ['--symmetric', '--cipher-algo', 'AES256',
                                               '--output', str(partial), str(tar_path)])
    if done.returncode != 0 or not partial.exists():
        ui.fail('Could not lock the kit: %s' % common.last_line(done.stderr))
        return 2
    ui.say('  Opening it again with the passphrase, to check it...')
    opened = work / 'check.tar.gz'
    done = gpg(shell, gnupg_home, passphrase, ['--decrypt', '--output', str(opened),
                                               str(partial)])
    try:
        with tarfile.open(opened, 'r:gz') as tar:
            got = sorted(m.name for m in tar.getmembers() if m.isfile())
    except (OSError, tarfile.TarError) as error:
        got = []
        ui.log('check: %s' % error)
    if done.returncode != 0 or got != wanted:
        partial.unlink(missing_ok=True)
        ui.fail('The kit did not open again as it was written (%s). Nothing was kept; run '
                'this again.' % (common.last_line(done.stderr) or '%d of %d files'
                                 % (len(set(got) & set(wanted)), len(wanted))))
        return 2
    os.replace(partial, final)
    shell.run(['gpgconf', '--kill', 'gpg-agent'], env=dict(os.environ, GNUPGHOME=str(gnupg_home)),
              timeout=10)
    shell.run(['sync'], timeout=300)
    ui.ok("The kit is %s (%d MB): code %s, %d files, the plugs' pairing %s, the SSH key %s."
          % (final, final.stat().st_size // 2**20 or 1, commit[:7], len(files),
             'in it' if pairing else 'NOT in it', 'in it' if keys else 'NOT in it'))
    ui.say('')
    if made:
        ui.say('  Its passphrase, made for you. Write it down now, exactly, and keep it')
        ui.say('  where the passwords are kept: without it the kit cannot be opened.')
        ui.say('')
        # On the screen only: ui.say would keep it in the record file too.
        print('        %s' % passphrase, flush=True)
        ui.log('(the passphrase was shown on the screen, and is not kept here)')
        ui.say('')
    ui.say('READY: eject the stick (the arrow beside it in the Files window). Then, on a')
    ui.say('computer with internet, add the kit to the passwords repository\'s Releases')
    ui.say('and delete the older kit there, as the manual says ("Station Kit").')
    return 0


def running_station(shell):
    """Return the station programs running, by process name."""
    out = shell.run(['ps', '-C', ','.join(common.STATION_PROCESSES), '-o', 'comm='],
                    timeout=10).stdout
    return sorted(set(out.split()))


# --- at the exhibit ----------------------------------------------------------------

def gdm_autologin(text, user):
    """Return custom.conf's text with automatic login on for `user`, under [daemon]."""
    lines = text.splitlines()
    out, in_daemon, done = [], False, set()
    wanted = {'AutomaticLoginEnable': 'true', 'AutomaticLogin': user}
    for line in lines:
        section = re.match(r'\s*\[(.+)\]\s*$', line)
        if section:
            if in_daemon:
                out += ['%s = %s' % (k, v) for k, v in wanted.items() if k not in done]
                done.update(wanted)
            in_daemon = section.group(1) == 'daemon'
            out.append(line)
            continue
        key = re.match(r'\s*#?\s*(AutomaticLoginEnable|AutomaticLogin)\s*=', line)
        if in_daemon and key and key.group(1) not in done:
            out.append('%s = %s' % (key.group(1), wanted[key.group(1)]))
            done.add(key.group(1))
            continue
        out.append(line)
    if in_daemon:
        out += ['%s = %s' % (k, v) for k, v in wanted.items() if k not in done]
        done.update(wanted)
    if not done:
        out += ['[daemon]'] + ['%s = %s' % (k, v) for k, v in wanted.items()]
    return '\n'.join(out) + '\n'


def autologin_user(text):
    """Return the user GDM logs in automatically, or '' when it does not."""
    section, values = None, {}
    for line in text.splitlines():
        found = re.match(r'\s*\[(.+)\]\s*$', line)
        if found:
            section = found.group(1)
            continue
        kv = re.match(r'\s*(AutomaticLoginEnable|AutomaticLogin)\s*=\s*(\S+)', line)
        if section == 'daemon' and kv:
            values[kv.group(1)] = kv.group(2)
    if values.get('AutomaticLoginEnable', '').lower() in ('true', '1', 'yes'):
        return values.get('AutomaticLogin', '')
    return ''


def wake_mac_in(unit_text):
    """Return the MAC a panel-sender unit's --wake-mac names, lower case, or ''."""
    found = re.search(r'--wake-mac\s+([0-9a-fA-F:]{17})', unit_text or '')
    return found.group(1).lower() if found else ''


class PlugLog:
    """What MatterPlug logs, into the record."""

    def __init__(self, ui):
        self.ui = ui

    def info(self, text):
        self.ui.log('plug: ' + text)

    warn = error = info


def station_plugs(home, env, log):
    """
    Return [(title, MatterPlug)] for the station's plugs, or None without chip-tool.

    The station's own code (power/switches.py, plug.py), so each plug is read
    exactly as the station and Power Switches read it.
    """
    src = str(REPO / 'src' / 'arm_station')
    if src not in sys.path:
        sys.path.insert(0, src)
    from arm_station.lights.settings import load_settings
    from arm_station.power import switches
    from arm_station.power.plug import MatterPlug
    if not switches.chip_tool_present():
        return None
    lights, _ = load_settings(Path(home) / '.config' / 'arm_station' / 'lights.toml')
    found = []
    for device in switches.devices(env, lights):
        plug = MatterPlug(device.plug_node, device.plug_endpoint, log, device.plug_name)
        found.append((device.title, plug))
    return found


class Setup:
    """Set up (or check) the station computer this runs on."""

    def __init__(self, ui, shell, args, home, workdir, plugs=None, gdm_conf=GDM_CONF):
        self.ui = ui
        self.shell = shell
        self.args = args
        self.home = Path(home)
        self.workdir = Path(workdir)
        self.plugs = plugs if plugs is not None else station_plugs
        self.gdm_conf = Path(gdm_conf)
        self.env = common.read_ros_env(self.home / '.config' / 'arm_station' / 'ros.env',
                                       os.environ)
        self.panel_password = None
        self.plug_states = {}
        self.panel_port = None

    def say_changed(self, what):
        """Record a change, or in --check say what would be changed."""
        self.ui.changed(what)

    # 1 ---------------------------------------------------------------------------
    def check_computer(self):
        """Return False when nothing more can be done here."""
        ui = self.ui
        ui.step(1, STEPS[0])
        running = running_station(self.shell)
        if running and not self.args.check:
            ui.fail('The station is still open (%s running). Close it with SHUT DOWN first, '
                    'then run this again.' % ', '.join(running))
            return False
        if running:
            ui.info('The station is open. That is fine for a check.')
        else:
            ui.ok('The station is closed.')
        user = os.environ.get('USER') or self.home.name
        if user == STATION_USER:
            ui.ok('Its user: %s.' % user)
        else:
            ui.warn('Its user is %s, not %s: the automatic login below is for %s.'
                    % (user, STATION_USER, user))
        if not (REPO / 'install' / 'setup.bash').is_file():
            ui.fail("The station's code is here but not built (%s). Restore the kit, as the "
                    'manual says ("New Disk").' % REPO)
            return False
        ui.ok("The station's code is here and built (%s)." % REPO)
        if not re.fullmatch(r'\d+', self.env.get('ROS_DOMAIN_ID', '')):
            ui.fail('Its ROS settings (~/.config/arm_station/ros.env) are missing. Restore '
                    'the kit, as the manual says ("New Disk").')
            return False
        ui.ok('Its ROS settings are here (ROS_DOMAIN_ID %s).' % self.env['ROS_DOMAIN_ID'])
        return True

    # 2 ---------------------------------------------------------------------------
    def profile(self, name):
        """Return {field: value} for a NetworkManager profile, or None if there is none."""
        fields = ('connection.interface-name', 'ipv4.method', 'ipv4.addresses',
                  'ipv4.routes', 'ipv4.never-default', 'ipv4.ignore-auto-dns',
                  'ipv6.method', 'connection.autoconnect-priority',
                  '802-3-ethernet.wake-on-lan')
        out = {}
        for field in fields:
            done = self.shell.run(['nmcli', '-g', field, 'connection', 'show', name], timeout=15)
            if done.returncode != 0:
                return None
            out[field] = done.stdout.strip()
        return out

    def want_profile(self, name, port, settings, kind):
        """Make the profile `name` hold `settings` on `port`. Return True if it does."""
        ui = self.ui
        have = self.profile(name)
        problems = []
        if have is not None:
            if have['connection.interface-name'] != port:
                problems.append('on %s, not %s' % (have['connection.interface-name'] or
                                                   'any port', port))
            for field, value in settings:
                current = have.get(field, '')
                if field in ('ipv4.addresses', 'ipv4.routes'):
                    # Every a.b.c.d/n in it, whichever way nmcli lays a route out
                    # (a next hop has no /n). Not read on a machine with
                    # NetworkManager: the dev laptop has none.
                    current = set(re.findall(r'\d+\.\d+\.\d+\.\d+/\d+', current))
                    value = set(value.split(','))
                    ok = value <= current if field == 'ipv4.routes' else value == current
                elif field == 'connection.autoconnect-priority':
                    ok = current.lstrip('-').isdigit() and int(current) >= int(value)
                elif field == '802-3-ethernet.wake-on-lan':
                    ok = 'magic' in current
                else:
                    ok = current == value
                if not ok:
                    problems.append('%s %s' % (field, have.get(field) or 'unset'))
            if not problems:
                ui.ok('%s: profile "%s" on %s.' % (kind, name, port))
                return True
        if self.args.check:
            ui.fail('%s: profile "%s" %s. Run this without --check to set it.'
                    % (kind, name, '; '.join(problems) if have else 'is missing'))
            return False
        flat = [item for pair in settings for item in pair]
        if have is None:
            argv = ['nmcli', 'connection', 'add', 'type', 'ethernet', 'ifname', port,
                    'con-name', name] + flat
        else:
            argv = ['nmcli', 'connection', 'modify', name,
                    'connection.interface-name', port] + flat
        done = self.shell.run(argv, timeout=30)
        if done.returncode != 0:
            ui.fail('%s: could not set profile "%s": %s'
                    % (kind, name, common.last_line(done.stderr)))
            return False
        self.say_changed('%s: profile "%s" set on %s' % (kind, name, port))
        up = self.shell.run(['nmcli', 'connection', 'up', name], timeout=60)
        if up.returncode != 0:
            ui.info('%s: profile "%s" is not up yet (%s). It comes up by itself once its '
                    'cable is in.' % (kind, name, common.last_line(up.stderr)))
        return True

    def network(self):
        """Give the router's port and the panel's port their profiles."""
        ui = self.ui
        ui.step(2, STEPS[1])
        devices = ethernet_devices(self.shell)
        usb = [n for n, kind in devices if kind == 'ethernet' and n.startswith('enx')]
        self.panel_port = built_in_port(devices)
        ok = True
        if not usb:
            ui.fail("No USB network adapter is plugged in. The router's cable goes into it: "
                    'plug it into a blue USB socket, then run this again.')
            ok = False
        elif len(usb) > 1:
            ui.fail('%d USB network adapters are plugged in (%s). Unplug all but the one '
                    "with the router's cable, then run this again." % (len(usb), ', '.join(usb)))
            ok = False
        else:
            ok = self.want_profile(
                ROUTER_PROFILE, usb[0],
                [('ipv4.method', 'manual'), ('ipv4.addresses', ','.join(ROUTER_ADDRESSES)),
                 ('ipv4.never-default', 'yes'), ('ipv4.ignore-auto-dns', 'yes'),
                 ('connection.autoconnect-priority', str(PROFILE_PRIORITY))],
                "The router's port") and ok
        if self.panel_port is None:
            ui.fail('This computer has no built-in network port for the control panel.')
            return False
        ok = self.want_profile(
            PANEL_PROFILE, self.panel_port,
            [('ipv4.method', 'manual'), ('ipv4.addresses', PANEL_ADDRESS),
             ('ipv4.routes', PANEL_ROUTE), ('ipv4.never-default', 'yes'),
             ('ipv6.method', 'link-local'), ('802-3-ethernet.wake-on-lan', 'magic'),
             ('connection.autoconnect-priority', str(PROFILE_PRIORITY))],
            "The control panel's port") and ok
        return ok

    # 3 ---------------------------------------------------------------------------
    def panel_link(self):
        """Return an ssh link to the panel's computer that works, or None."""
        ui = self.ui
        link = common.ArmLink(self.shell, PANEL_HOST, self.workdir, user=PANEL_USER)
        done = link.run('true', timeout=20)
        if done.returncode == 0:
            return link
        reason = common.last_line(done.stderr)
        if 'Permission denied' not in reason:
            ui.warn("The control panel's computer did not answer at %s (%s). Is its switch "
                    "on, and its cable in this computer's built-in port? Run this again "
                    'with it on, so it can wake this computer.' % (PANEL_HOST, reason))
            return None
        if self.args.check:
            ui.info("The control panel's computer does not take this computer's key: this "
                    'check cannot read it.')
            return None
        self.panel_password = self.panel_password or self.ui.password(
            "The control panel's computer asks for its password. Password: ")
        link = common.ArmLink(self.shell, PANEL_HOST, self.workdir, user=PANEL_USER,
                              password=self.panel_password)
        done = link.run('true', timeout=20)
        if done.returncode == 0:
            return link
        ui.warn("Could not log in to the control panel's computer (%s). Run this again "
                'with its password.' % common.last_line(done.stderr))
        return None

    def panel_wake(self):
        """Make the panel's computer wake this one, by its built-in port's address."""
        ui = self.ui
        ui.step(3, STEPS[2])
        mac = port_mac(self.shell, self.panel_port)
        if not mac:
            ui.warn("Could not read the built-in port's network address: the control "
                    'panel cannot be told how to wake this computer.')
            return
        try:
            in_code = wake_mac_in(PANEL_UNIT_IN_CODE.read_text(encoding='utf-8'))
        except OSError:
            in_code = ''
        link = self.panel_link()
        if link is None:
            return
        unit = link.run('cat %s' % PANEL_UNIT, timeout=20)
        have = wake_mac_in(unit.stdout) if unit.returncode == 0 else ''
        if not have:
            ui.info("The control panel's computer does not wake a station computer "
                    '(no --wake-mac in its panel-sender service).')
            return
        if have == mac:
            ui.ok('The control panel wakes this computer (%s).' % mac)
        elif self.args.check:
            ui.fail('The control panel wakes %s, not this computer (%s). Run this without '
                    '--check to tell it.' % (have, mac))
            return
        else:
            if not ui.yes("Tell the control panel's computer to wake this one (%s, not %s)?"
                          % (mac, have)):
                ui.warn('The control panel still wakes %s: switch 1 will not start this '
                        'computer.' % have)
                return
            command = ("sudo -n sed -i 's/--wake-mac [0-9a-fA-F:]*/--wake-mac %s/' %s && "
                       'sudo -n systemctl daemon-reload && '
                       'sudo -n systemctl restart panel-sender' % (mac, PANEL_UNIT))
            done = link.run(command, timeout=60)
            again = link.run('cat %s' % PANEL_UNIT, timeout=20)
            if done.returncode != 0 or wake_mac_in(again.stdout) != mac:
                ui.fail("Could not change the control panel's wake-up address: %s"
                        % common.last_line(done.stderr))
                return
            self.say_changed("The control panel's computer now wakes this one (%s)" % mac)
        if in_code and in_code != mac:
            ui.info("The code's own copy of the panel's service (scripts/panel-sender.service) "
                    'still names %s. Tell the team, so that installing it again does not '
                    'put the old address back.' % in_code)

    # 4 ---------------------------------------------------------------------------
    def icons_and_login(self):
        """Put back the two icons, the panel keeper's autostart and the automatic login."""
        ui = self.ui
        ui.step(4, STEPS[3])
        apps = self.home / '.local' / 'share' / 'applications'
        installs = (
            ("The station's icon", apps / 'arm-station.desktop',
             [str(REPO / 'scripts' / 'run_station.sh'), '--install-launcher']),
            ('The Power Switches icon', apps / 'power-switches.desktop',
             [str(REPO / 'scripts' / 'run_power_switches.sh'), '--install-launcher']),
            ("The control panel's keeper, started at login",
             self.home / '.config' / 'autostart' / 'arm-panel-keeper.desktop',
             [str(REPO / 'scripts' / 'run_panel_keeper.sh'), '--install-autostart']),
        )
        for what, path, argv in installs:
            if path.is_file():
                ui.ok('%s is installed.' % what)
            elif self.args.check:
                ui.fail('%s is missing. Run this without --check to put it back.' % what)
            else:
                done = self.shell.run(argv, timeout=120)
                if done.returncode == 0 and path.is_file():
                    self.say_changed('%s put back' % what)
                else:
                    ui.fail('Could not put back %s: %s'
                            % (what.lower(), common.last_line(done.stderr or done.stdout)))
        user = os.environ.get('USER') or self.home.name
        try:
            text = self.gdm_conf.read_text(encoding='utf-8')
        except OSError:
            text = ''
        if autologin_user(text) == user:
            ui.ok('It logs in as %s by itself when it starts.' % user)
            return
        if self.args.check:
            ui.fail('It does not log in by itself, so switch 1 would stop at the login '
                    'screen. Run this without --check to set it.')
            return
        new = self.workdir / 'custom.conf'
        new.write_text(gdm_autologin(text, user), encoding='utf-8')
        ui.say("  To log in by itself it needs this computer's password once (sudo):")
        # sudo asks on the terminal itself: its stdin is not taken here.
        done = self.shell.run(['sudo', 'install', '-m', '644', str(new), str(self.gdm_conf)],
                              timeout=300)
        if done.returncode != 0:
            ui.fail('Could not set the automatic login: %s' % common.last_line(done.stderr))
            return
        self.say_changed('It now logs in as %s by itself when it starts' % user)

    # 5 ---------------------------------------------------------------------------
    def smart_plugs(self):
        """Read each plug the station switches."""
        ui = self.ui
        ui.step(5, STEPS[4])
        if running_station(self.shell):
            ui.info('Skipped while the station is open: it reads the plugs itself.')
            return
        try:
            plugs = self.plugs(self.home, self.env, PlugLog(ui))
        except Exception as error:  # the station's own code, which may be broken here
            ui.fail("Could not load the station's plug code: %s" % error)
            return
        if plugs is None:
            ui.fail('chip-tool, which switches the plugs, is not installed. Restore the kit, '
                    'as the manual says ("New Disk").')
            return
        for label, plug in plugs:
            state = plug.is_on(tries=1)
            self.plug_states[label] = state
            if state is None:
                ui.fail('%s plug: did not answer. Check it is plugged in. If this computer '
                        'was not restored from the kit, the plugs must be paired with it '
                        'again: call for help.' % label)
            else:
                ui.ok('%s plug: %s.' % (label, 'ON' if state else 'OFF'))

    # 6 ---------------------------------------------------------------------------
    def other_computers(self):
        """Reach the camera computer and the arm, and run the station's own check."""
        ui = self.ui
        ui.step(6, STEPS[5])
        others = (
            ('The camera computer', 'CAMERAS', self.env.get('CAMERA_PI_HOST') or
             cam.DEFAULT_PI_HOST, cam.PI_USER, 'new_camera_pi_setup.py --check'),
            ('The arm', 'REAL ARM', self.env.get('MYCOBOT_HOST') or common.DEFAULT_ARM_HOST,
             common.ARM_USER, 'new_arm_setup.py --check'),
        )
        for what, plug, host, user, program in others:
            if self.plug_states.get(plug) is False:
                ui.info('%s is switched off, so it was not tried.' % what)
                continue
            done = common.ArmLink(self.shell, host, self.workdir, user=user).run(
                'true', timeout=20)
            if done.returncode == 0:
                ui.ok("%s takes this computer's login (%s@%s)." % (what, user, host))
            else:
                why = common.last_line(done.stderr)
                ui.warn("%s did not take this computer's login (%s). If it is on, run "
                        '~/arm_ws/scripts/%s.' % (what, why, program))
        done = self.shell.run([str(REPO / 'scripts' / 'run_station.sh'), '--check'],
                              timeout=120)
        out = (done.stdout or '') + (done.stderr or '')
        ui.log('run_station.sh --check:\n' + out)
        bad = [line.strip() for line in out.splitlines()
               if re.search(r'MISSING|UNDER|its address is not up', line)]
        if done.returncode != 0:
            ui.fail("The station's own check stopped: %s" % common.last_line(out))
        elif bad:
            for line in bad:
                ui.warn("The station's own check: %s" % line)
        else:
            ui.ok("The station's own check (run_station.sh --check) found nothing wrong.")

    def summary(self):
        """Say READY or NOT READY."""
        ui = self.ui
        ui.say('')
        ui.say('=' * 64)
        if ui.changes:
            ui.say('Changed:')
            for change in ui.changes:
                ui.say('  - ' + change)
        if ui.failures:
            ui.say('NOT READY: %d problem(s) to fix:' % len(ui.failures))
            for n, text in enumerate(ui.failures, 1):
                ui.say('  %d. %s' % (n, text))
            ui.say('Fix them, then run this again: what is already done is skipped.')
        else:
            ui.say('READY: the station computer is set up. Its BIOS settings cannot be')
            ui.say('checked from here: the manual lists them.')
        ui.say('A record of this run is in %s' % ui.log_path)
        ui.say('=' * 64)

    def run(self):
        """Run every step. Return the exit status."""
        mode = 'Check the station computer' if self.args.check else \
            'Set up this station computer'
        self.ui.say(mode)
        if self.check_computer():
            self.network()
            self.panel_wake()
            self.icons_and_login()
            self.smart_plugs()
            self.other_computers()
        self.summary()
        return 1 if self.ui.failures else 0


def main(argv=None):
    """Parse the arguments and run."""
    parser = argparse.ArgumentParser(
        description="Make the station computer's restore kit (--kit), or set up a new "
                    'station computer. Run it on the station computer.')
    parser.add_argument('--kit', nargs='?', const='auto',
                        help='make the locked restore kit, on a USB stick (or the folder '
                             'given)')
    parser.add_argument('--check', action='store_true', help='only look; change nothing')
    parser.add_argument('--gpg-ok', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        sys.exit("Run this as the station's own user, not with sudo.")
    for tool in ('ssh', 'nmcli', 'ps', 'git'):
        if shutil.which(tool) is None:
            sys.exit('This computer has no %s, which this needs.' % tool)
    home = Path.home()
    logs = home / '.local' / 'share' / 'arm_station' / 'new_station_setup'
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / ('%s.log' % datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S'))
    ui = common.Ui(log_path, sys.stdout.isatty(), steps=STEPS)
    ui.log('new_station_setup.py %s, from %s' % (' '.join(argv or sys.argv[1:]), REPO))
    with tempfile.TemporaryDirectory(prefix='new_station_setup_') as workdir:
        os.chmod(workdir, 0o700)
        try:
            if args.kit:
                return make_kit(ui, common.Shell(), args, home, workdir)
            return Setup(ui, common.Shell(), args, home, workdir).run()
        except KeyboardInterrupt:
            ui.say('')
            ui.say('Stopped. Run it again to carry on: what is done is skipped.')
            return 2


if __name__ == '__main__':
    sys.exit(main())
