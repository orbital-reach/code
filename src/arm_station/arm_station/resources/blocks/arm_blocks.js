// The station's Scratch blocks (D-050), for TurboWarp Desktop.
//
// block_bridge serves this file at http://localhost:8000/arm_blocks.js, and
// TurboWarp loads an extension from that address WITHOUT its sandbox and
// without asking (docs/block-coding.md s9.6): the starter project names it,
// so its blocks are there when it opens. It needs no sandbox to hear the
// stop sign and to draw on the stage. It talks to block_bridge over a
// WebSocket on the same port and nowhere else (the protocol is in
// arm_station/blocks/node.py's docstring).
//
// Each command block waits until the arm has finished, because a block
// that returns a Promise holds its script until it resolves. A block that
// cannot finish makes the sprite say why and stops the program.
//
// The stage shows the arm: a picture drawn from what the bridge sends
// (arm_station/blocks/picture.py), from the ARM VIEW's own viewpoint, on the
// stage's video layer - above the backdrop, under the pen and the sprites.
(function (Scratch) {
  'use strict';
  if (!Scratch.extensions.unsandboxed) {
    throw new Error('The arm blocks must run without the sandbox.');
  }

  const URL = 'ws://localhost:8000';
  const RETRY_MS = 2000;
  const EXTENSION_ID = 'armblocks';
  const runtime = Scratch.vm.runtime;

  let socket = null;
  let nextId = 1;
  const waiting = new Map();   // request id -> resolve(reply)
  let ready = false;
  let message = 'Not connected to the station.';
  let arm = null;              // the last picture: chain, jaws, tool, box

  function connect() {
    if (socket !== null) return;
    socket = new WebSocket(URL);
    socket.onmessage = (event) => {
      let reply;
      try {
        reply = JSON.parse(event.data);
      } catch (e) {
        return;
      }
      if (reply.picture) {
        arm = reply.picture;
        picture.draw();
        return;
      }
      if (reply.status) {
        ready = !!reply.status.ready;
        message = reply.status.said;
        picture.draw();
        return;
      }
      if (typeof reply.said === 'string') message = reply.said;
      const resolve = waiting.get(reply.id);
      if (resolve) {
        waiting.delete(reply.id);
        resolve(reply);
      }
    };
    socket.onclose = () => {
      socket = null;
      ready = false;
      arm = null;
      message = 'Not connected to the station.';
      for (const resolve of waiting.values()) {
        resolve({ok: false, said: 'The station stopped answering.'});
      }
      waiting.clear();
      picture.draw();
      setTimeout(connect, RETRY_MS);
    };
  }

  function send(request) {
    if (socket === null || socket.readyState !== WebSocket.OPEN) {
      return Promise.resolve({ok: false, said: 'Not connected to the station.'});
    }
    const id = nextId++;
    request.id = id;
    return new Promise((resolve) => {
      waiting.set(id, resolve);
      socket.send(JSON.stringify(request));
    });
  }

  // A block that failed: the program stops there, and the sprite says why.
  // In that order: stopping clears every speech bubble, so a sprite that
  // spoke first was silenced at once (seen in TurboWarp, 2026-10-28).
  function finish(util, reply) {
    if (reply.ok) return;
    runtime.stopAll();
    runtime.emit('SAY', util.target, 'say', reply.said);
  }

  // --- the picture on the stage ---------------------------------------------

  // The ARM VIEW's camera (arm_description/rviz/station_arm.rviz: an orbit
  // view, yaw and pitch 45 degrees, 0.95 m from a point 0.18 m up).
  const VIEW = {yaw: Math.PI / 4, pitch: Math.PI / 4, distance: 0.95,
                focal: [0.03, 0.0, 0.18], fovY: Math.PI / 4};
  const SCALE = 2;              // canvas pixels per stage pixel: sharp lines
  const LINK_M = 0.034;         // how thick a link is drawn, metres
  const JAW_M = 0.012;
  const BASE_M = 0.065;         // the base's radius on the floor
  const FLOOR = [[-0.3, -0.3, 0], [0.3, 0.3, 0]];   // without walls
  // The same colours as RViz's axes, which the ARM VIEW shows.
  const AXES = [['forward', [1, 0, 0], '#ff4d6a'],
                ['left', [0, 1, 0], '#3fd46a'],
                ['up', [0, 0, 1], '#4c97ff']];
  const FONT = 'Helvetica, Arial, sans-serif';

  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                           a[0] * b[1] - a[1] * b[0]];
  const unit = (a) => {
    const n = Math.hypot(a[0], a[1], a[2]);
    return [a[0] / n, a[1] / n, a[2] / n];
  };

  class Camera {
    constructor(width, height) {
      const cp = Math.cos(VIEW.pitch);
      this.eye = [VIEW.focal[0] + VIEW.distance * cp * Math.cos(VIEW.yaw),
                  VIEW.focal[1] + VIEW.distance * cp * Math.sin(VIEW.yaw),
                  VIEW.focal[2] + VIEW.distance * Math.sin(VIEW.pitch)];
      this.f = unit(sub(VIEW.focal, this.eye));
      this.r = unit(cross(this.f, [0, 0, 1]));
      this.u = cross(this.r, this.f);
      this.cx = width / 2;
      this.cy = height / 2;
      this.px = (height / 2) / Math.tan(VIEW.fovY / 2);
    }

    // [x, y on the canvas, depth in metres]
    at(p) {
      const v = sub(p, this.eye);
      const z = dot(v, this.f);
      const s = this.px / z;
      return [this.cx + dot(v, this.r) * s, this.cy - dot(v, this.u) * s, z];
    }

    // Pixels a length in metres takes at a depth.
    size(metres, depth) {
      return metres * this.px / depth;
    }
  }

  function words(tool) {
    const part = (value, plus, minus) => {
      const cm = Math.round(Math.abs(value) * 100);
      return cm === 0 ? null : `${cm} cm ${value >= 0 ? plus : minus}`;
    };
    const parts = [part(tool[0], 'forward', 'back'),
                   part(tool[1], 'left', 'right'),
                   part(tool[2], 'up', 'down')].filter((p) => p !== null);
    return 'Tool: ' + (parts.length ? parts.join(' · ') : 'at the base');
  }

  class Picture {
    constructor() {
      this.canvas = null;
      this.skin = null;
      this.drawable = null;
      this.shown = true;        // the show/hide block
      this.inProject = false;   // the project uses the arm's blocks
    }

    visible() {
      return this.shown && this.inProject;
    }

    // The stage keeps its picture when another project is loaded, so it
    // shows only while the project has an arm block in it.
    checkProject() {
      this.inProject = runtime.targets.some((target) =>
        Object.values(target.blocks._blocks).some((block) =>
          block.opcode.startsWith(EXTENSION_ID + '_')));
      this.draw();
    }

    draw() {
      const renderer = runtime.renderer;
      if (!renderer) return;
      if (!this.visible()) {
        if (this.drawable !== null) {
          renderer.updateDrawableVisible(this.drawable, false);
          runtime.requestRedraw();
        }
        return;
      }
      const width = runtime.stageWidth * SCALE;
      const height = runtime.stageHeight * SCALE;
      if (this.canvas === null) this.canvas = document.createElement('canvas');
      if (this.canvas.width !== width) this.canvas.width = width;
      if (this.canvas.height !== height) this.canvas.height = height;
      paint(this.canvas.getContext('2d'), width, height);
      if (this.skin === null) {
        this.skin = renderer.createBitmapSkin(this.canvas, SCALE);
        this.drawable = renderer.createDrawable('video');
        renderer.updateDrawableSkinId(this.drawable, this.skin);
      } else {
        renderer.updateBitmapSkin(this.skin, this.canvas, SCALE);
      }
      renderer.updateDrawableVisible(this.drawable, true);
      runtime.requestRedraw();
    }
  }

  function paint(g, width, height) {
    const cam = new Camera(width, height);
    const box = arm && arm.box;
    const floor = box ? [[box[0][0], box[0][1], box[0][2]],
                         [box[1][0], box[1][1], box[0][2]]] : FLOOR;
    const fz = floor[0][2];

    // Space, as the ARM VIEW has it.
    const sky = g.createLinearGradient(0, 0, 0, height);
    sky.addColorStop(0, '#060914');
    sky.addColorStop(1, '#141c38');
    g.fillStyle = sky;
    g.fillRect(0, 0, width, height);
    g.fillStyle = 'rgba(255, 255, 255, 0.7)';
    for (let i = 0; i < 70; i++) {
      const x = (i * 7919 % 997) / 997 * width;
      const y = (i * 104729 % 991) / 991 * height;
      g.fillRect(x, y, SCALE * (i % 3 === 0 ? 1.5 : 1), SCALE * (i % 3 === 0 ? 1.5 : 1));
    }

    const path = (points, close) => {
      g.beginPath();
      points.forEach((p, i) => {
        const [x, y] = cam.at(p);
        if (i === 0) g.moveTo(x, y); else g.lineTo(x, y);
      });
      if (close) g.closePath();
    };
    const corner = (x, y, z) => [x, y, z];
    const [lo, hi] = floor;

    // The floor, with a line every 10 cm.
    path([corner(lo[0], lo[1], fz), corner(hi[0], lo[1], fz),
          corner(hi[0], hi[1], fz), corner(lo[0], hi[1], fz)], true);
    g.fillStyle = 'rgba(70, 100, 170, 0.35)';
    g.fill();
    g.strokeStyle = 'rgba(150, 180, 240, 0.35)';
    g.lineWidth = SCALE;
    for (let x = Math.ceil(lo[0] * 10) / 10; x <= hi[0] + 1e-9; x += 0.1) {
      path([corner(x, lo[1], fz), corner(x, hi[1], fz)]);
      g.stroke();
    }
    for (let y = Math.ceil(lo[1] * 10) / 10; y <= hi[1] + 1e-9; y += 0.1) {
      path([corner(lo[0], y, fz), corner(hi[0], y, fz)]);
      g.stroke();
    }

    // The walls behind the arm, as glass; the ones in front, as edges only.
    const walls = [];
    if (box) {
      const [a, b] = box;
      walls.push({n: [-1, 0, 0], c: [a[0], (a[1] + b[1]) / 2, (a[2] + b[2]) / 2],
                  p: [[a[0], a[1], a[2]], [a[0], b[1], a[2]], [a[0], b[1], b[2]], [a[0], a[1], b[2]]]});
      walls.push({n: [1, 0, 0], c: [b[0], (a[1] + b[1]) / 2, (a[2] + b[2]) / 2],
                  p: [[b[0], a[1], a[2]], [b[0], b[1], a[2]], [b[0], b[1], b[2]], [b[0], a[1], b[2]]]});
      walls.push({n: [0, -1, 0], c: [(a[0] + b[0]) / 2, a[1], (a[2] + b[2]) / 2],
                  p: [[a[0], a[1], a[2]], [b[0], a[1], a[2]], [b[0], a[1], b[2]], [a[0], a[1], b[2]]]});
      walls.push({n: [0, 1, 0], c: [(a[0] + b[0]) / 2, b[1], (a[2] + b[2]) / 2],
                  p: [[a[0], b[1], a[2]], [b[0], b[1], a[2]], [b[0], b[1], b[2]], [a[0], b[1], b[2]]]});
      for (const wall of walls) {
        wall.behind = dot(wall.n, sub(cam.eye, wall.c)) < 0;
        if (!wall.behind) continue;
        path(wall.p, true);
        g.fillStyle = 'rgba(61, 127, 214, 0.16)';
        g.fill();
        g.strokeStyle = 'rgba(120, 170, 255, 0.6)';
        g.lineWidth = 1.5 * SCALE;
        g.stroke();
      }
    }

    // The base, a disc on the floor.
    const disc = [];
    for (let i = 0; i < 32; i++) {
      const t = i / 32 * 2 * Math.PI;
      disc.push([BASE_M * Math.cos(t), BASE_M * Math.sin(t), fz]);
    }
    path(disc, true);
    g.fillStyle = '#5b6578';
    g.fill();

    if (arm && arm.chain && arm.chain.length) {
      const line = (a, b, metres, colour, edge) => {
        const pa = cam.at(a);
        const pb = cam.at(b);
        const w = cam.size(metres, (pa[2] + pb[2]) / 2);
        g.lineCap = 'round';
        g.beginPath();
        g.moveTo(pa[0], pa[1]);
        g.lineTo(pb[0], pb[1]);
        if (edge) {
          g.strokeStyle = edge;
          g.lineWidth = w + 3 * SCALE;
          g.stroke();
        }
        g.strokeStyle = colour;
        g.lineWidth = w;
        g.stroke();
      };
      const onFloor = (p) => [p[0], p[1], fz];

      // Its shadow, straight down: where it is over the floor.
      for (let i = 0; i + 1 < arm.chain.length; i++) {
        line(onFloor(arm.chain[i]), onFloor(arm.chain[i + 1]), LINK_M,
             'rgba(0, 0, 0, 0.35)');
      }
      for (const [pivot, tip] of arm.jaws || []) {
        line(onFloor(pivot), onFloor(tip), JAW_M, 'rgba(0, 0, 0, 0.35)');
      }

      for (let i = 0; i + 1 < arm.chain.length; i++) {
        line(arm.chain[i], arm.chain[i + 1], LINK_M, '#e9eef7', '#2a3550');
      }
      for (const p of arm.chain.slice(1)) {
        const [x, y, z] = cam.at(p);
        g.beginPath();
        g.arc(x, y, cam.size(LINK_M * 0.45, z), 0, 2 * Math.PI);
        g.fillStyle = '#3d7fd6';
        g.fill();
      }
      for (const [pivot, tip] of arm.jaws || []) {
        line(pivot, tip, JAW_M, '#ffab19', '#7a4a00');
      }

      // The tool point, and a dashed line down to the floor under it.
      if (arm.tool) {
        const top = cam.at(arm.tool);
        const under = cam.at(onFloor(arm.tool));
        g.setLineDash([4 * SCALE, 4 * SCALE]);
        g.strokeStyle = 'rgba(255, 230, 120, 0.8)';
        g.lineWidth = 1.5 * SCALE;
        g.beginPath();
        g.moveTo(top[0], top[1]);
        g.lineTo(under[0], under[1]);
        g.stroke();
        g.setLineDash([]);
        g.beginPath();
        g.ellipse(under[0], under[1], 6 * SCALE, 3 * SCALE, 0, 0, 2 * Math.PI);
        g.stroke();
        g.beginPath();
        g.arc(top[0], top[1], 4.5 * SCALE, 0, 2 * Math.PI);
        g.fillStyle = '#ffe680';
        g.fill();
        g.strokeStyle = '#7a5a00';
        g.lineWidth = 1.5 * SCALE;
        g.stroke();
      }
    }

    // The walls' edges in front of the arm, faint, so they hide nothing.
    for (const wall of walls) {
      if (wall.behind) continue;
      path(wall.p, true);
      g.strokeStyle = 'rgba(120, 170, 255, 0.35)';
      g.lineWidth = 1.5 * SCALE;
      g.stroke();
    }

    // Which way each block's direction is, in the corner.
    const ox = width - 58 * SCALE;
    const oy = height - 52 * SCALE;
    g.font = `bold ${11 * SCALE}px ${FONT}`;
    g.textAlign = 'center';
    g.textBaseline = 'middle';
    for (const [name, v, colour] of AXES) {
      const dx = dot(v, cam.r);
      const dy = -dot(v, cam.u);
      const n = Math.hypot(dx, dy);
      const ex = ox + dx / n * 26 * SCALE;
      const ey = oy + dy / n * 26 * SCALE;
      g.strokeStyle = colour;
      g.fillStyle = colour;
      g.lineWidth = 3 * SCALE;
      g.lineCap = 'round';
      g.beginPath();
      g.moveTo(ox, oy);
      g.lineTo(ex, ey);
      g.stroke();
      const t = Math.atan2(ey - oy, ex - ox);
      g.beginPath();
      g.moveTo(ex + Math.cos(t) * 5 * SCALE, ey + Math.sin(t) * 5 * SCALE);
      g.lineTo(ex + Math.cos(t + 2.4) * 6 * SCALE, ey + Math.sin(t + 2.4) * 6 * SCALE);
      g.lineTo(ex + Math.cos(t - 2.4) * 6 * SCALE, ey + Math.sin(t - 2.4) * 6 * SCALE);
      g.closePath();
      g.fill();
      g.fillText(name, ox + dx / n * 42 * SCALE, oy + dy / n * 40 * SCALE);
    }

    // Where the tool is, in the blocks' words; and why the arm will not
    // move, when it will not.
    g.textAlign = 'left';
    g.textBaseline = 'top';
    g.font = `bold ${12 * SCALE}px ${FONT}`;
    if (arm && arm.tool) {
      g.fillStyle = '#ffe680';
      g.fillText(words(arm.tool), 8 * SCALE, 8 * SCALE);
    }
    if (!arm) {
      g.textAlign = 'center';
      g.textBaseline = 'middle';
      g.fillStyle = '#ffffff';
      g.fillText('Waiting for the arm on the station…', width / 2, height / 2);
    }
    if (!ready) {
      g.textAlign = 'center';
      g.textBaseline = 'top';
      g.font = `bold ${12 * SCALE}px ${FONT}`;
      const text = message;
      const w = g.measureText(text).width + 16 * SCALE;
      g.fillStyle = 'rgba(255, 171, 25, 0.92)';
      g.fillRect((width - w) / 2, 28 * SCALE, w, 22 * SCALE);
      g.fillStyle = '#1e1400';
      g.fillText(text, width / 2, 33 * SCALE);
    }
  }

  const picture = new Picture();

  class ArmBlocks {
    getInfo() {
      return {
        id: EXTENSION_ID,
        name: 'Robot arm',
        color1: '#3d7fd6',
        blocks: [
          {
            opcode: 'move',
            blockType: Scratch.BlockType.COMMAND,
            text: 'move [DIRECTION] [CM] cm',
            arguments: {
              DIRECTION: {type: Scratch.ArgumentType.STRING, menu: 'directions',
                          defaultValue: 'up'},
              CM: {type: Scratch.ArgumentType.NUMBER, defaultValue: 5},
            },
          },
          {
            opcode: 'gripper',
            blockType: Scratch.BlockType.COMMAND,
            text: '[TO] the gripper',
            arguments: {
              TO: {type: Scratch.ArgumentType.STRING, menu: 'gripper',
                   defaultValue: 'open'},
            },
          },
          {
            opcode: 'home',
            blockType: Scratch.BlockType.COMMAND,
            text: 'go home',
          },
          '---',
          {
            opcode: 'isReady',
            blockType: Scratch.BlockType.BOOLEAN,
            text: 'arm ready?',
          },
          {
            opcode: 'said',
            blockType: Scratch.BlockType.REPORTER,
            text: 'arm message',
          },
          {
            opcode: 'tool',
            blockType: Scratch.BlockType.REPORTER,
            text: 'tool [AXIS] cm',
            arguments: {
              AXIS: {type: Scratch.ArgumentType.STRING, menu: 'axes',
                     defaultValue: 'up'},
            },
          },
          '---',
          {
            opcode: 'showPicture',
            blockType: Scratch.BlockType.COMMAND,
            text: '[SHOW] the arm picture',
            arguments: {
              SHOW: {type: Scratch.ArgumentType.STRING, menu: 'show',
                     defaultValue: 'hide'},
            },
          },
        ],
        menus: {
          directions: {
            acceptReporters: true,
            items: ['forward', 'back', 'left', 'right', 'up', 'down'],
          },
          gripper: {
            acceptReporters: false,
            items: ['open', 'close'],
          },
          axes: {
            acceptReporters: false,
            items: ['forward', 'left', 'up'],
          },
          show: {
            acceptReporters: false,
            items: ['show', 'hide'],
          },
        },
      };
    }

    move(args, util) {
      return send({do: 'move', direction: String(args.DIRECTION),
                   cm: Scratch.Cast.toNumber(args.CM)})
        .then((reply) => finish(util, reply));
    }

    gripper(args, util) {
      return send({do: 'gripper', to: String(args.TO)})
        .then((reply) => finish(util, reply));
    }

    home(args, util) {
      return send({do: 'home'}).then((reply) => finish(util, reply));
    }

    isReady() {
      return ready;
    }

    said() {
      return message;
    }

    // Where the tool point is from the base, in cm: forward, left or up.
    tool(args) {
      const i = ['forward', 'left', 'up'].indexOf(String(args.AXIS));
      if (i < 0 || !arm || !arm.tool) return '';
      return Math.round(arm.tool[i] * 1000) / 10;
    }

    showPicture(args) {
      picture.shown = String(args.SHOW) !== 'hide';
      picture.draw();
    }
  }

  // The stop sign: the arm lets go at once.
  runtime.on('PROJECT_STOP_ALL', () => {
    if (socket !== null && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({do: 'stop'}));
    }
  });
  // A new project starts with the picture shown, if it uses the arm.
  runtime.on('PROJECT_LOADED', () => {
    picture.shown = true;
    picture.checkProject();
  });
  runtime.on('PROJECT_CHANGED', () => {
    if (!picture.inProject) picture.checkProject();
  });

  connect();
  Scratch.extensions.register(new ArmBlocks());
  picture.checkProject();
})(Scratch);
