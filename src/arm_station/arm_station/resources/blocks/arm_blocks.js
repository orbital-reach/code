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
// The stage shows the arm: RViz's own 3D models, placed from what the bridge
// sends (arm_station/blocks/picture.py) and drawn with three.js, which the
// bridge serves too; sticks where 3D cannot be drawn. From the ARM VIEW's
// own viewpoint, on the stage's video layer - above the backdrop, under the
// pen and the sprites.
(function (Scratch) {
  'use strict';
  if (!Scratch.extensions.unsandboxed) {
    throw new Error('The arm blocks must run without the sandbox.');
  }
  // Which groups of blocks (GROUPS, below) this run is for: the address's
  // ?group=, or every group. A project names each group with an address of
  // its own (blocks/starter.py), and TurboWarp runs the file once for each,
  // one after another, each run having to register something. With one
  // address for all five, it started all five loads before the first had
  // finished, missed that they were the same, and ran the file five times:
  // every group listed five times, five connections fighting over the
  // bridge's one; and a later run that registered nothing failed the
  // project's loading (2026-10-29). So the first run sets everything up,
  // and a later one only registers its group, on the first run's state.
  let asked = null;
  try {
    // window's: this file's own URL, below, is the bridge's address.
    const group = new window.URL(document.currentScript.src).searchParams.get('group');
    if (group) asked = group.split(',');
  } catch (e) {
    asked = null;
  }
  if (window.armBlocksCore) {
    window.armBlocksCore.register(asked, Scratch);
    return;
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
  let scene = null;            // the simulation scene (blocks/scene.py), or null
  let look = null;             // its scenery, grid, walls and parts (scene.py's look_message)
  let lastAdded = '';          // the name of the last thing a program added
  let allKinds = [];           // the whole catalogue, while no twin runs
  // The tool the arm flies with (power/tool.py's word) and the magnet's
  // state, from the bridge's status (D-057); null until heard.
  let flown = null;
  let magnetState = null;
  // The say block's phrases, and whether a grown-up has let the station
  // say typed words too, from the bridge's status (D-068). The bridge
  // decides what is said; these only fill the menu and show the block.
  let phrases = ['Hello!'];
  let typing = false;

  // Show or hide "say my own words" (hideFromPalette is read by getInfo).
  function refreshMission() {
    const manager = Scratch.vm.extensionManager;
    if (manager && manager.refreshBlocks) {
      Promise.resolve(manager.refreshBlocks('armmission')).catch(() => {});
    }
  }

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
      if (reply.model) {
        arm3d.setModel(reply.model.visuals || []);
        return;
      }
      if (reply.look) {
        look = reply.look;
        arm3d.setLook(look);
        picture.request();
        return;
      }
      if ('scene' in reply) {
        scene = reply.scene;
        if (reply.kinds) allKinds = reply.kinds;
        arm3d.setScene(scene);
        picture.request();
        return;
      }
      if (reply.picture) {
        arm = reply.picture;
        picture.request();
        return;
      }
      if (reply.status) {
        ready = !!reply.status.ready;
        message = reply.status.said;
        flown = reply.status.tool || null;
        magnetState = typeof reply.status.magnet === 'boolean' ? reply.status.magnet : null;
        if (Array.isArray(reply.status.phrases) && reply.status.phrases.length) {
          phrases = reply.status.phrases.map(String);
        }
        if (!!reply.status.typing !== typing) {
          typing = !!reply.status.typing;
          refreshMission();
        }
        picture.request();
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
      scene = null;
      look = null;
      flown = null;
      magnetState = null;
      message = 'Not connected to the station.';
      for (const resolve of waiting.values()) {
        resolve({ok: false, said: 'The station stopped answering.'});
      }
      waiting.clear();
      picture.request();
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
  //
  // The starter project's programs are on the Stage (2026-10-29: with the
  // Stage selected Scratch shows no Motion blocks to mistake for the arm's),
  // and the Stage has no speech bubble: there, what went wrong is a banner
  // over the arm picture for SAID_FOR_MS. A program on a sprite still has
  // the sprite say it.
  const SAID_FOR_MS = 6000;
  let spoken = null;           // {text, until}: the Stage's last failure
  function finish(util, reply) {
    if (reply.ok) return;
    runtime.stopAll();
    if (util.target && !util.target.isStage) {
      runtime.emit('SAY', util.target, 'say', reply.said);
      return;
    }
    spoken = {text: reply.said, until: Date.now() + SAID_FOR_MS};
    picture.request();
    setTimeout(() => picture.request(), SAID_FOR_MS + 100);
  }

  // --- the picture on the stage ---------------------------------------------

  // The ARM VIEW's camera (arm_description/rviz/station_arm.rviz: an orbit
  // view, yaw and pitch 45 degrees, 0.95 m from a point 0.18 m up).
  const VIEW = {yaw: Math.PI / 4, pitch: Math.PI / 4, distance: 0.95,
                focal: [0.03, 0.0, 0.18], fovY: Math.PI / 4};
  const SCALE = 2;              // canvas pixels per stage pixel: sharp lines
  const DRAW_EVERY_MS = 50;     // the stage is drawn at most this often
  const LINK_M = 0.034;         // how thick a link is drawn, metres
  const JAW_M = 0.012;
  const BASE_M = 0.065;         // the base's radius on the floor
  const FLOOR = [[-0.3, -0.3], [0.3, 0.3]];   // x and y, without walls
  // The same colours as RViz's axes, which the ARM VIEW shows.
  // Labelled x, y and z, as base_link's (the operator's choice, 2026-10-29):
  // x forward, y left, z up.
  const AXES = [['x', [1, 0, 0], '#ff4d6a'],
                ['y', [0, 1, 0], '#3fd46a'],
                ['z', [0, 0, 1], '#4c97ff']];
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

  // The floor's height in base_link, m: the picture's, which the node sends
  // walls or not. 0.070 since 2026-11-30, where joint 1 begins; a program's
  // z counts up from it, as base_link's z counted up from the old floor.
  function floorZ() {
    return arm && typeof arm.floor === 'number' ? arm.floor : 0;
  }

  // Where the tool is, in x, y and z, as the corner's axes name them, in
  // the floor grid's squares (5 cm each): z up from the floor.
  function words(tool) {
    const sq = (value) => Math.round(value / 0.05 * 10) / 10;
    return `Tool: x ${sq(tool[0])} · y ${sq(tool[1])} · z ${sq(tool[2] - floorZ())} squares`;
  }

  // --- the arm in 3D ----------------------------------------------------------

  // RViz's own models, placed where TF says each link is, drawn by three.js
  // (resources/blocks/vendor/, served by the bridge) on a canvas of its own
  // with a shadow on the floor, and laid over the 2D floor and walls. Until it
  // has loaded, or where it cannot (no WebGL), the stick picture stands in.
  const BASE_URL = 'http://localhost:8000';
  const THREE_FILES = ['three.min.js', 'ColladaLoader.js', 'STLLoader.js'];

  // A URDF or scene colour (0-1, as RViz and Gazebo take it) for three.js,
  // which works in linear light and shows it as sRGB.
  function colour(rgba) {
    return new window.THREE.Color(rgba[0], rgba[1], rgba[2]).convertSRGBToLinear();
  }

  function loadScript(url) {
    return new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = url;
      script.onload = resolve;
      script.onerror = () => reject(new Error('could not load ' + url));
      document.head.appendChild(script);
    });
  }

  // The twin's walls are drawn, unless its look says a program or a
  // background took them away (the invisible walls stand either way).
  function wallsShown() {
    return !(scene && look && look.walls === false);
  }

  // A room's ceiling and what hangs from it: the twin's cameras are inside
  // the spaceship bay (its ceiling at 0.75 m), the stage's eye is above it,
  // at 0.85 m, and saw nothing but the roof (2026-10-29). So scenery starting
  // above CUTAWAY_M near the arm is left out, as a dollhouse leaves its lid
  // off; the sky's planets and the Earth, over 3 m away, are not near.
  const CUTAWAY_M = 0.55;
  const CUTAWAY_NEAR_M = 1.5;
  function overhead(part, group) {
    const c = Math.cos(group.rotation.z), s = Math.sin(group.rotation.z);
    const x = group.position.x + c * part.xyz[0] - s * part.xyz[1];
    const y = group.position.y + s * part.xyz[0] + c * part.xyz[1];
    const bottom = group.position.z + part.xyz[2] - part.size[2] / 2;
    return bottom > CUTAWAY_M && Math.hypot(x, y) < CUTAWAY_NEAR_M;
  }

  // One part of the twin's scenery or of a thing (arm_interfaces/ScenePart),
  // as Gazebo makes it from SDF: a sphere's and a cylinder's radius from
  // the size's x alone, SDF's roll, pitch and yaw about fixed axes.
  function partMesh(part) {
    const T = window.THREE;
    const [sx, sy, sz] = part.size;
    const geometry = part.shape === 'box' ? new T.BoxGeometry(sx, sy, sz)
      : part.shape === 'sphere' ? new T.SphereGeometry(sx / 2, 16, 12)
      : new T.CylinderGeometry(sx / 2, sx / 2, sz, 24).rotateX(Math.PI / 2);
    const c = colour(part.rgba);
    const mesh = new T.Mesh(geometry, new T.MeshStandardMaterial({
      color: c, roughness: 0.7, emissive: part.glow ? c : 0x000000,
      emissiveIntensity: part.glow ? 1 : 0,
      transparent: part.rgba[3] < 1, opacity: part.rgba[3]}));
    mesh.position.set(part.xyz[0], part.xyz[1], part.xyz[2]);
    mesh.rotation.set(part.rpy[0], part.rpy[1], part.rpy[2], 'ZYX');
    return mesh;
  }

  class Arm3D {
    constructor() {
      this.state = 'off';       // off, loading, ready, failed
      this.visuals = null;
      this.links = new Map();   // link name -> THREE.Group at the link's pose
    }

    start() {
      if (this.state !== 'off') return;
      this.state = 'loading';
      let loaded = Promise.resolve();
      if (!(window.THREE && window.THREE.ColladaLoader && window.THREE.STLLoader)) {
        for (const name of THREE_FILES) {
          loaded = loaded.then(() => loadScript(`${BASE_URL}/vendor/${name}`));
        }
      }
      loaded.then(() => {
        this.build();
        this.state = 'ready';
        if (this.visuals) this.setModel(this.visuals);
        this.setLook(look);
        picture.request();
      }).catch((error) => {
        console.warn('Robot arm: no 3D picture, drawing sticks.', error);
        this.state = 'failed';
        picture.request();
      });
    }

    build() {
      const T = window.THREE;
      this.canvas = document.createElement('canvas');
      this.renderer = new T.WebGLRenderer({canvas: this.canvas, antialias: true,
                                           alpha: true, preserveDrawingBuffer: true});
      this.renderer.setPixelRatio(1);
      this.renderer.setClearColor(0x000000, 0);
      this.renderer.outputEncoding = T.sRGBEncoding;
      this.renderer.shadowMap.enabled = true;
      this.renderer.shadowMap.type = T.PCFSoftShadowMap;
      this.scene = new T.Scene();
      this.hemisphere = new T.HemisphereLight(0xe8eeff, 0x404858, 0.85);
      this.scene.add(this.hemisphere);
      // The sun high over the front left, so the shadow falls back and right.
      const sun = this.sun = new T.DirectionalLight(0xffffff, 0.8);
      sun.position.set(0.5, 0.4, 1.6);
      sun.castShadow = true;
      sun.shadow.mapSize.set(2048, 2048);
      Object.assign(sun.shadow.camera, {left: -0.6, right: 0.6, top: 0.6,
                                        bottom: -0.6, near: 0.2, far: 4});
      sun.shadow.bias = -0.0005;
      this.scene.add(sun);
      this.scene.add(sun.target);
      // The gripper's flashlight, when the simulation's is on.
      this.torch = new T.SpotLight(0xfff4d2, 0, 2.0, 0.45, 0.5, 1.5);
      this.scene.add(this.torch);
      this.scene.add(this.torch.target);
      this.floor = new T.Mesh(new T.PlaneGeometry(1, 1),
                              new T.ShadowMaterial({opacity: 0.4}));
      this.floor.receiveShadow = true;
      this.scene.add(this.floor);
      this.camera = new T.PerspectiveCamera(VIEW.fovY * 180 / Math.PI, 4 / 3, 0.01, 10);
      this.camera.up.set(0, 0, 1);
      // Textures arrive after their models: draw again when they have.
      this.manager = new T.LoadingManager();
      this.manager.onLoad = () => picture.request();
    }

    setModel(visuals) {
      this.visuals = visuals;
      if (this.state === 'off') this.start();
      if (this.state !== 'ready') return;
      const T = window.THREE;
      for (const group of this.links.values()) this.scene.remove(group);
      this.links.clear();
      for (const v of visuals) {
        let group = this.links.get(v.link);
        if (!group) {
          group = new T.Group();
          group.visible = false;
          this.links.set(v.link, group);
          this.scene.add(group);
        }
        // The visual's origin in its link: URDF's rpy is Rz(y) Ry(p) Rx(r).
        const holder = new T.Group();
        holder.position.set(v.xyz[0], v.xyz[1], v.xyz[2]);
        holder.rotation.set(v.rpy[0], v.rpy[1], v.rpy[2], 'ZYX');
        group.add(holder);
        const material = v.rgba ? new T.MeshStandardMaterial({
          color: colour(v.rgba),
          roughness: 0.6, metalness: 0.05,
          transparent: v.rgba[3] < 1, opacity: v.rgba[3]}) : null;
        const plain = () => material || new T.MeshStandardMaterial({color: 0xcfd6e0});
        const add = (object) => {
          object.traverse((part) => {
            if (!part.isMesh) return;
            part.castShadow = true;
            if (material) part.material = material;
          });
          holder.add(object);
          picture.request();
        };
        const failed = (error) => console.warn('Robot arm: no model', v.url, error);
        if (v.shape === 'mesh') {
          holder.scale.set(v.scale[0], v.scale[1], v.scale[2]);
          const url = BASE_URL + v.url;
          if (/\.dae$/i.test(url)) {
            // As RViz draws it: its loader ignores a file's up axis
            // (librviz_rendering sets IMPORT_COLLADA_IGNORE_UP_DIRECTION), and
            // ColladaLoader turns a Z_UP file over, which put the myCobot's
            // link4 - its one Z_UP file - a quarter turn off, the wrist apart
            // from the elbow (2026-10-28). Undo that turn; keep its units.
            new T.ColladaLoader(this.manager).load(url, (dae) => {
              dae.scene.quaternion.identity();
              add(dae.scene);
            }, undefined, failed);
          } else if (/\.stl$/i.test(url)) {
            new T.STLLoader(this.manager).load(url, (geometry) => {
              geometry.computeVertexNormals();
              add(new T.Mesh(geometry, plain()));
            }, undefined, failed);
          }
        } else if (v.shape === 'box') {
          add(new T.Mesh(new T.BoxGeometry(v.size[0], v.size[1], v.size[2]), plain()));
        } else if (v.shape === 'cylinder') {
          // three's cylinders stand along y, URDF's along z.
          const geometry = new T.CylinderGeometry(v.size[0], v.size[0], v.size[1], 32);
          geometry.rotateX(Math.PI / 2);
          add(new T.Mesh(geometry, plain()));
        } else if (v.shape === 'sphere') {
          add(new T.Mesh(new T.SphereGeometry(v.size[0], 32, 16), plain()));
        }
      }
    }

    // The twin's scenery, sky, ground and grid, each a group of parts, and
    // the parts each thing carries: drawn as Gazebo draws them, from the
    // same list (arm_interfaces/SceneLook), so the stage looks like the
    // SIMULATION views. Made again whenever the look changes.
    setLook(state) {
      if (this.state !== 'ready') return;
      const T = window.THREE;
      if (this.lookGroup) this.scene.remove(this.lookGroup);
      this.lookGroup = new T.Group();
      this.scene.add(this.lookGroup);
      this.thingParts = new Map();
      const groups = new Map();
      for (const g of state ? state.groups : []) {
        const group = new T.Group();
        group.position.set(g.xyz[0], g.xyz[1], g.xyz[2]);
        group.rotation.set(0, 0, g.yaw);
        groups.set(g.name, group);
        this.lookGroup.add(group);
      }
      for (const part of state ? state.parts : []) {
        const group = groups.get(part.owner);
        if (group) {
          if (overhead(part, group)) continue;
          const mesh = partMesh(part);
          mesh.receiveShadow = true;
          group.add(mesh);
        } else {
          if (!this.thingParts.has(part.owner)) this.thingParts.set(part.owner, []);
          this.thingParts.get(part.owner).push(part);
        }
      }
      this.lookVersion = (this.lookVersion || 0) + 1;
      this.setScene(scene);
    }

    // The simulation's things, in their own shapes and colours with the
    // parts they carry, made again whenever the scene or its look is (a
    // reset, another mission, a thing added or recoloured).
    setScene(state) {
      if (this.state !== 'ready') return;
      const T = window.THREE;
      const key = state ? `${this.lookVersion}#${state.name}#${state.generation}#` +
                          state.things.map((t) => t.name + t.rgba.join(':')).join(',') : '';
      if (key === this.sceneKey) return;
      this.sceneKey = key;
      if (this.sceneGroup) this.scene.remove(this.sceneGroup);
      this.sceneGroup = new T.Group();
      this.sceneMeshes = new Map();
      this.scene.add(this.sceneGroup);
      for (const thing of state ? state.things : []) {
        const group = new T.Group();
        let body = null;
        // Drawn only by its parts in the simulation (a rock, a spaceship):
        // its own shape is the rules' box, and not drawn.
        if (thing.visible !== false) {
          const [sx, sy, sz] = thing.size;
          const geometry = thing.shape === 'cylinder'
            ? new T.CylinderGeometry(sx / 2, sx / 2, sz, 32).rotateX(Math.PI / 2)
            : new T.BoxGeometry(sx, sy, sz);
          body = new T.Mesh(geometry, new T.MeshStandardMaterial({
            color: colour(thing.rgba), roughness: 0.5,
            transparent: thing.rgba[3] < 1, opacity: thing.rgba[3]}));
          body.castShadow = true;
          body.receiveShadow = true;
          group.add(body);
        }
        for (const part of (this.thingParts && this.thingParts.get(thing.name)) || []) {
          const mesh = partMesh(part);
          mesh.castShadow = true;
          mesh.receiveShadow = true;
          group.add(mesh);
        }
        this.sceneGroup.add(group);
        this.sceneMeshes.set(thing.name, {group, body});
      }
    }

    // The enclosure's walls, as the 2D picture drew them: glass behind the
    // arm, faint edges in front. In 3D, or the scenery would cover them.
    setWalls(box) {
      const T = window.THREE;
      const key = box ? JSON.stringify(box) : '';
      if (key === this.wallsKey) return;
      this.wallsKey = key;
      if (this.wallGroup) this.scene.remove(this.wallGroup);
      this.wallGroup = new T.Group();
      this.walls = [];
      this.scene.add(this.wallGroup);
      if (!box) return;
      const [a, b] = box;
      const sides = [
        {n: [-1, 0, 0], p: [[a[0], a[1], a[2]], [a[0], b[1], a[2]], [a[0], b[1], b[2]], [a[0], a[1], b[2]]]},
        {n: [1, 0, 0], p: [[b[0], a[1], a[2]], [b[0], b[1], a[2]], [b[0], b[1], b[2]], [b[0], a[1], b[2]]]},
        {n: [0, -1, 0], p: [[a[0], a[1], a[2]], [b[0], a[1], a[2]], [b[0], a[1], b[2]], [a[0], a[1], b[2]]]},
        {n: [0, 1, 0], p: [[a[0], b[1], a[2]], [b[0], b[1], a[2]], [b[0], b[1], b[2]], [a[0], b[1], b[2]]]},
      ];
      for (const side of sides) {
        const corners = side.p.map((c) => new T.Vector3(c[0], c[1], c[2]));
        const glass = new T.Mesh(
          new T.BufferGeometry().setFromPoints([corners[0], corners[1], corners[2],
                                                corners[0], corners[2], corners[3]]),
          new T.MeshBasicMaterial({color: 0x3d7fd6, transparent: true, opacity: 0.16,
                                   side: T.DoubleSide, depthWrite: false}));
        const edges = new T.LineLoop(
          new T.BufferGeometry().setFromPoints(corners),
          new T.LineBasicMaterial({color: 0x78aaff, transparent: true, opacity: 0.6}));
        this.wallGroup.add(glass);
        this.wallGroup.add(edges);
        const centre = corners.reduce((s, c) => s.add(c), new T.Vector3()).multiplyScalar(0.25);
        this.walls.push({n: side.n, c: centre, glass, edges});
      }
    }

    // Whether render() will draw the walls, so the 2D picture leaves them out.
    drawsWalls() {
      return this.state === 'ready' && !!arm && !!arm.links;
    }

    // The arm drawn on its own canvas, or null where the sticks must do.
    render(width, height, cam, floor) {
      if (this.state !== 'ready' || !arm || !arm.links) return null;
      if (this.sceneGroup) {
        this.sceneGroup.visible = !!scene;
        for (const thing of scene ? scene.things : []) {
          const made = this.sceneMeshes.get(thing.name);
          if (!made) continue;
          made.group.position.set(thing.centre[0], thing.centre[1], thing.centre[2]);
          made.group.rotation.set(0, 0, thing.yaw);
          if (!made.body) continue;
          // The goal's platform glows once its tower is built, as the
          // twin's green light does.
          const glow = scene.goal_met && thing.name === scene.goal_platform;
          made.body.material.emissive.setHex(glow ? 0x22ff55 : 0x000000);
          made.body.material.emissiveIntensity = glow ? 0.7 : 0;
        }
      }
      // The scenery only while the twin runs: its look outlasts it.
      if (this.lookGroup) this.lookGroup.visible = !!scene;
      this.setWalls(wallsShown() ? arm.box : null);
      for (const wall of this.walls) {
        const behind = (wall.n[0] * (cam.eye[0] - wall.c.x) + wall.n[1] * (cam.eye[1] - wall.c.y)
                        + wall.n[2] * (cam.eye[2] - wall.c.z)) < 0;
        wall.glass.visible = behind;
        wall.edges.material.opacity = behind ? 0.6 : 0.35;
      }
      // The simulation's light and flashlight.
      const look = scene || {};
      const level = lightLevel(look);
      const tint = look.light === 'colour' && look.light_colour ? look.light_colour
        : look.light === 'sunset' ? [1, 0.7, 0.5] : [1, 1, 1];
      this.hemisphere.intensity = 0.85 * Math.max(0.12, level);
      // Tinted too: the scenery is 3D now, over the 2D picture's tint.
      this.hemisphere.color.setRGB(0.91 * tint[0], 0.93 * tint[1], tint[2]);
      this.sun.intensity = 0.8 * level;
      this.sun.color.setRGB(tint[0], tint[1], tint[2]);
      const torchOn = !!(look.flashlight && arm.tool && arm.tool_axis);
      this.torch.intensity = torchOn ? 3 : 0;
      if (torchOn) {
        const [x, y, z] = arm.tool;
        const [ax, ay, az] = arm.tool_axis;
        this.torch.position.set(x, y, z);
        this.torch.target.position.set(x + ax, y + ay, z + az);
        this.torch.target.updateMatrixWorld();
      }
      let shown = 0;
      for (const [name, group] of this.links) {
        const pose = arm.links[name];
        group.visible = !!pose && group.children.some((h) => h.children.length);
        if (!group.visible) continue;
        group.position.set(pose[0], pose[1], pose[2]);
        group.quaternion.set(pose[3], pose[4], pose[5], pose[6]);
        shown++;
      }
      if (shown === 0) return null;
      const [lo, hi] = floor;
      // Above the twin's ground sheet (its top at 0.5 mm), or the two flicker.
      this.floor.position.set((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2] + 0.0012);
      this.floor.scale.set(hi[0] - lo[0], hi[1] - lo[1], 1);
      this.renderer.setSize(width, height, false);
      this.camera.aspect = width / height;
      this.camera.position.set(cam.eye[0], cam.eye[1], cam.eye[2]);
      this.camera.lookAt(VIEW.focal[0], VIEW.focal[1], VIEW.focal[2]);
      this.camera.updateProjectionMatrix();
      this.renderer.render(this.scene, this.camera);
      return this.canvas;
    }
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

    // Draw soon, once, from whatever is newest then. Messages only ask:
    // drawing on each one fell behind where a draw takes longer than the
    // messages' 50 ms - 115 ms under software rendering (2026-10-28) - and
    // TurboWarp, busy drawing, stopped reading the bridge's WebSocket,
    // which closed it for a missed ping mid-program.
    request() {
      if (this.timer) return;
      const wait = Math.max(0, (this.drawnAt || 0) + DRAW_EVERY_MS - performance.now());
      this.timer = setTimeout(() => {
        this.timer = null;
        this.draw();
      }, wait);
    }

    // The stage keeps its picture when another project is loaded, so it
    // shows only while the project has an arm block in it.
    checkProject() {
      this.inProject = runtime.targets.some((target) =>
        Object.values(target.blocks._blocks).some((block) =>
          GROUP_IDS.some((id) => block.opcode.startsWith(id + '_'))));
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
      arm3d.start();
      const width = runtime.stageWidth * SCALE;
      const height = runtime.stageHeight * SCALE;
      if (this.canvas === null) this.canvas = document.createElement('canvas');
      if (this.canvas.width !== width) this.canvas.width = width;
      if (this.canvas.height !== height) this.canvas.height = height;
      paint(this.canvas.getContext('2d'), width, height);
      this.drawnAt = performance.now();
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

  // The arm as sticks: where three.js or WebGL is not there, and the
  // picture before the 3D models have loaded.
  function paintSticks(g, cam, fz, path) {
    // The base, a disc on the floor.
    const disc = [];
    for (let i = 0; i < 32; i++) {
      const t = i / 32 * 2 * Math.PI;
      disc.push([BASE_M * Math.cos(t), BASE_M * Math.sin(t), fz]);
    }
    path(disc, true);
    g.fillStyle = '#5b6578';
    g.fill();

    if (!arm || !arm.chain || !arm.chain.length) return;
    const onFloor = (p) => [p[0], p[1], fz];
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
  }

  // An rgba of 0-1 numbers as a CSS colour, scaled.
  function css(rgba, scale) {
    const c = (v) => Math.round(Math.max(0, Math.min(1, v * scale)) * 255);
    return `rgb(${c(rgba[0])}, ${c(rgba[1])}, ${c(rgba[2])})`;
  }

  function brightness(rgba) {
    return 0.3 * rgba[0] + 0.59 * rgba[1] + 0.11 * rgba[2];
  }

  // How bright the simulation's light is, 0-1, as its presets set the twin's
  // sun (arm_gazebo's sim_scenes.LIGHTS).
  const LIGHT_LEVELS = {day: 1, sunset: 0.7, night: 0.2, dark: 0.06};
  function lightLevel(look) {
    if (look.light === 'colour' && look.light_colour) {
      return Math.max(0.06, brightness(look.light_colour));
    }
    return LIGHT_LEVELS[look.light] !== undefined ? LIGHT_LEVELS[look.light] : 1;
  }

  // The flashlight's spot on the floor: where the tool's +z meets it, and how
  // wide its cone (the twin's beam opens 0.45 rad) is there. Null when off,
  // or pointing at nothing below.
  function flashlightSpot(look, fz) {
    if (!look.flashlight || !arm || !arm.tool || !arm.tool_axis) return null;
    const [ax, ay, az] = arm.tool_axis;
    if (az > -0.15) return null;
    const t = (fz - arm.tool[2]) / az;
    return {at: [arm.tool[0] + ax * t, arm.tool[1] + ay * t, fz],
            radius: Math.max(0.01, t * Math.tan(0.45))};
  }

  function paint(g, width, height) {
    const cam = new Camera(width, height);
    const box = arm && arm.box;
    const floor = box ? [[box[0][0], box[0][1], box[0][2]],
                         [box[1][0], box[1][1], box[0][2]]]
      : [[FLOOR[0][0], FLOOR[0][1], floorZ()], [FLOOR[1][0], FLOOR[1][1], floorZ()]];
    const fz = floor[0][2];

    // Space, as the ARM VIEW has it; or the simulation's own sky, when a
    // mission or a program has given it one; or, with neither, the twin's
    // own light grey world (about 200-212 of 255 in its cameras, 2026-10-29).
    const sky = g.createLinearGradient(0, 0, 0, height);
    const look = scene || {};
    const plainTwin = !!scene && !look.sky;
    if (look.sky) {
      sky.addColorStop(0, css(look.sky, 0.75));
      sky.addColorStop(1, css(look.sky, 1));
    } else if (plainTwin) {
      sky.addColorStop(0, '#d4d4d4');
      sky.addColorStop(1, '#c6c6c6');
    } else {
      sky.addColorStop(0, '#060914');
      sky.addColorStop(1, '#141c38');
    }
    g.fillStyle = sky;
    g.fillRect(0, 0, width, height);
    g.fillStyle = 'rgba(255, 255, 255, 0.7)';
    const starry = !plainTwin && !(look.sky && brightness(look.sky) > 0.3);
    for (let i = 0; i < (starry ? 70 : 0); i++) {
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
    g.fillStyle = look.ground ? css(look.ground, 1)
      : plainTwin ? '#cccccc' : 'rgba(70, 100, 170, 0.35)';
    g.fill();
    g.strokeStyle = plainTwin ? 'rgba(90, 100, 120, 0.35)' : 'rgba(150, 180, 240, 0.35)';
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
    if (box && wallsShown() && !arm3d.drawsWalls()) {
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

    const onFloor = (p) => [p[0], p[1], fz];
    // The simulation's light: everything behind the arm darkens with it.
    const light = lightLevel(look);
    if (light < 0.99) {
      g.fillStyle = `rgba(0, 0, 8, ${(0.92 * (1 - light)).toFixed(3)})`;
      g.fillRect(0, 0, width, height);
    }
    // A coloured light, or the sunset, tints what it lights.
    const tint = look.light === 'colour' && look.light_colour ? look.light_colour
      : look.light === 'sunset' ? [1, 0.6, 0.35] : null;
    if (tint) {
      g.save();
      g.globalCompositeOperation = 'multiply';
      g.fillStyle = css(tint, 1);
      g.globalAlpha = 0.55;
      g.fillRect(0, 0, width, height);
      g.restore();
    }
    // Where the flashlight's beam meets the floor.
    const beam = flashlightSpot(look, fz);
    if (beam) {
      const [bx, by, bz] = cam.at(beam.at);
      const r = cam.size(beam.radius, bz);
      const glow = g.createRadialGradient(bx, by, 0, bx, by, r);
      glow.addColorStop(0, 'rgba(255, 244, 210, 0.75)');
      glow.addColorStop(1, 'rgba(255, 244, 210, 0)');
      g.fillStyle = glow;
      g.beginPath();
      g.ellipse(bx, by, r, r * 0.6, 0, 0, 2 * Math.PI);
      g.fill();
    }
    // The arm: RViz's own models in 3D where three.js loaded, sticks where not.
    const solid = arm3d.render(width, height, cam, floor);
    if (solid !== null) {
      g.drawImage(solid, 0, 0, width, height);
    } else {
      paintSticks(g, cam, fz, path);
    }

    // The tool point, and a dashed line down to the floor under it.
    if (arm && arm.tool) {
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
    } else if (spoken && Date.now() < spoken.until) {
      // A failed block on the Stage: in a red box, wrapped to the picture.
      g.textAlign = 'center';
      g.textBaseline = 'top';
      g.font = `bold ${12 * SCALE}px ${FONT}`;
      const lines = [];
      let line = '';
      for (const word of spoken.text.split(' ')) {
        const next = line ? `${line} ${word}` : word;
        if (line && g.measureText(next).width > width - 48 * SCALE) {
          lines.push(line);
          line = word;
        } else {
          line = next;
        }
      }
      if (line) lines.push(line);
      const w = Math.max(...lines.map((l) => g.measureText(l).width)) + 20 * SCALE;
      const h = lines.length * 16 * SCALE + 10 * SCALE;
      g.fillStyle = 'rgba(214, 52, 64, 0.94)';
      g.fillRect((width - w) / 2, 28 * SCALE, w, h);
      g.fillStyle = '#ffffff';
      lines.forEach((l, i) => g.fillText(l, width / 2, 33 * SCALE + i * 16 * SCALE));
    }
  }

  const arm3d = new Arm3D();
  const picture = new Picture();

  const AXIS_NAMES = ['forward', 'left', 'up'];

  // m. One square of the floor grid, which the blocks count in (arm_gazebo's
  // sim_scenes.GRID_SQUARE_M; test_blocks.py checks the two).
  const SQUARE_M = 0.05;
  function inSquares(metres) {
    return Math.round(metres / SQUARE_M * 10) / 10;
  }

  // Whether a student can see a thing: its own box is drawn, or it is drawn
  // by its parts alone (the rocket's engine, a satellite, a rock). A thing
  // with neither, such as the stand a floating astronaut rests on, is the
  // rules' only and stays out of the menus. Until 2026-11-02 every thing
  // drawn by its parts was left out too, so once added one could not be
  // removed, moved or picked in any menu.
  function seen(thing) {
    if (thing.visible !== false) return true;
    return !!(look && (look.parts || []).some((p) => p.owner === thing.name));
  }

  // The things in the open mission's simulation, for the menus: their
  // labels to read, their names to send.
  function thingItems(kind) {
    const things = (scene && scene.things || []).filter((t) =>
      seen(t) && (!kind || t.kind === kind));
    if (!things.length) return [{text: '(nothing in the simulation)', value: ''}];
    return things.map((t) => ({text: t.label, value: t.name}));
  }

  // The blocks' words for power/tool.py's (D-057): the flexible gripper is
  // the digger, the adaptive one the gripper (D-063, amended 2026-12-04).
  const TOOL_NAMES = {flexible_gripper: 'digger', adaptive_gripper: 'gripper',
                      magnet: 'magnet', none: 'nothing',
                      lidar: 'lidar'};

  function findThing(wanted) {
    const key = String(wanted).replace(/_/g, ' ').trim().toLowerCase();
    return (scene && scene.things || []).find((t) =>
      t.name.toLowerCase() === String(wanted).toLowerCase() || t.label.toLowerCase() === key);
  }

  class ArmBlocks {
    // Every block, as one list; each group below shows its own (ArmGroup).
    allInfo() {
      return {
        id: EXTENSION_ID,
        name: 'Robot arm',
        color1: '#3d7fd6',
        blocks: [
          {blockType: Scratch.BlockType.LABEL, text: 'Move the arm'},
          {
            opcode: 'move',
            blockType: Scratch.BlockType.COMMAND,
            text: 'move [DIRECTION] [N] squares',
            arguments: {
              DIRECTION: {type: Scratch.ArgumentType.STRING, menu: 'directions',
                          defaultValue: 'up'},
              N: {type: Scratch.ArgumentType.NUMBER, defaultValue: 1},
            },
          },
          {
            opcode: 'moveTo',
            blockType: Scratch.BlockType.COMMAND,
            text: 'move to x [F] y [L] z [U]',
            arguments: {
              F: {type: Scratch.ArgumentType.NUMBER, defaultValue: 4},
              L: {type: Scratch.ArgumentType.NUMBER, defaultValue: 0},
              U: {type: Scratch.ArgumentType.NUMBER, defaultValue: 4},
            },
          },
          {
            opcode: 'moveAbove',
            blockType: Scratch.BlockType.COMMAND,
            text: 'move above the [THING]',
            arguments: {
              THING: {type: Scratch.ArgumentType.STRING, menu: 'things'},
            },
          },
          {
            opcode: 'moveDown',
            blockType: Scratch.BlockType.COMMAND,
            text: 'move down until the arm stops',
          },
          {
            opcode: 'point',
            blockType: Scratch.BlockType.COMMAND,
            text: 'point the gripper [TO]',
            arguments: {
              TO: {type: Scratch.ArgumentType.STRING, menu: 'pointing',
                   defaultValue: 'down'},
            },
          },
          {
            opcode: 'home',
            blockType: Scratch.BlockType.COMMAND,
            text: 'go home',
          },
          {
            opcode: 'speed',
            blockType: Scratch.BlockType.COMMAND,
            text: 'set arm speed to [SPEED]',
            arguments: {
              SPEED: {type: Scratch.ArgumentType.STRING, menu: 'speeds',
                      defaultValue: 'normal'},
            },
          },
          {blockType: Scratch.BlockType.LABEL, text: 'Tool'},
          {
            opcode: 'gripper',
            blockType: Scratch.BlockType.COMMAND,
            text: '[TO] the gripper',
            arguments: {
              TO: {type: Scratch.ArgumentType.STRING, menu: 'gripper',
                   defaultValue: 'open'},
            },
          },
          // The arm on the screen's tool, changed by a program (D-057). The
          // real arm's is the station's TOOL dropdown, never a program's.
          {
            opcode: 'useTool',
            blockType: Scratch.BlockType.COMMAND,
            text: 'use the [TOOL]',
            arguments: {
              TOOL: {type: Scratch.ArgumentType.STRING, menu: 'tools',
                     defaultValue: 'magnet'},
            },
          },
          {
            opcode: 'magnet',
            blockType: Scratch.BlockType.COMMAND,
            text: 'turn the magnet [ON]',
            arguments: {
              ON: {type: Scratch.ArgumentType.STRING, menu: 'onOff',
                   defaultValue: 'on'},
            },
          },
          {
            opcode: 'magnetOn',
            blockType: Scratch.BlockType.BOOLEAN,
            text: 'magnet on?',
          },
          {
            opcode: 'toolName',
            blockType: Scratch.BlockType.REPORTER,
            text: 'tool on the arm',
          },
          {
            opcode: 'isHolding',
            blockType: Scratch.BlockType.BOOLEAN,
            text: 'holding something?',
          },
          {
            opcode: 'holding',
            blockType: Scratch.BlockType.REPORTER,
            text: 'what the gripper holds',
          },
          {blockType: Scratch.BlockType.LABEL, text: 'Mission in the simulation'},
          {
            opcode: 'whenGoal',
            blockType: Scratch.BlockType.HAT,
            text: 'when the mission’s tower is built',
            isEdgeActivated: true,
          },
          {
            opcode: 'goalMet',
            blockType: Scratch.BlockType.BOOLEAN,
            text: 'tower built?',
          },
          {
            opcode: 'towerHeight',
            blockType: Scratch.BlockType.REPORTER,
            text: 'blocks in the tower',
          },
          {
            opcode: 'thingAt',
            blockType: Scratch.BlockType.REPORTER,
            text: '[THING] [AXIS]',
            arguments: {
              THING: {type: Scratch.ArgumentType.STRING, menu: 'things'},
              AXIS: {type: Scratch.ArgumentType.STRING, menu: 'axes',
                     defaultValue: 'forward'},
            },
          },
          {
            opcode: 'resetScene',
            blockType: Scratch.BlockType.COMMAND,
            text: 'put the blocks back',
          },
          {blockType: Scratch.BlockType.LABEL, text: 'The simulation\u2019s world'},
          {
            opcode: 'background',
            blockType: Scratch.BlockType.COMMAND,
            text: 'set the background to [TO]',
            arguments: {
              TO: {type: Scratch.ArgumentType.STRING, menu: 'backgrounds',
                   defaultValue: 'space'},
            },
          },
          {
            opcode: 'skyColour',
            blockType: Scratch.BlockType.COMMAND,
            text: 'set the [WHICH] colour to [COLOUR]',
            arguments: {
              WHICH: {type: Scratch.ArgumentType.STRING, menu: 'skyGround',
                      defaultValue: 'sky'},
              COLOUR: {type: Scratch.ArgumentType.COLOR, defaultValue: '#3366cc'},
            },
          },
          {
            opcode: 'light',
            blockType: Scratch.BlockType.COMMAND,
            text: 'set the light to [TO]',
            arguments: {
              TO: {type: Scratch.ArgumentType.STRING, menu: 'lights',
                   defaultValue: 'night'},
            },
          },
          {
            opcode: 'lightColour',
            blockType: Scratch.BlockType.COMMAND,
            text: 'set the light colour to [COLOUR]',
            arguments: {
              COLOUR: {type: Scratch.ArgumentType.COLOR, defaultValue: '#ffaa66'},
            },
          },
          {
            opcode: 'flashlight',
            blockType: Scratch.BlockType.COMMAND,
            text: 'turn the flashlight [ON]',
            arguments: {
              ON: {type: Scratch.ArgumentType.STRING, menu: 'onOff',
                   defaultValue: 'on'},
            },
          },
          {
            opcode: 'walls',
            blockType: Scratch.BlockType.COMMAND,
            text: '[SHOW] the walls',
            arguments: {
              SHOW: {type: Scratch.ArgumentType.STRING, menu: 'show',
                     defaultValue: 'hide'},
            },
          },
          {
            opcode: 'invisibleWalls',
            blockType: Scratch.BlockType.COMMAND,
            text: 'turn the invisible walls [ON]',
            arguments: {
              ON: {type: Scratch.ArgumentType.STRING, menu: 'onOff',
                   defaultValue: 'off'},
            },
          },
          {
            opcode: 'grid',
            blockType: Scratch.BlockType.COMMAND,
            text: '[SHOW] the floor grid',
            arguments: {
              SHOW: {type: Scratch.ArgumentType.STRING, menu: 'show',
                     defaultValue: 'show'},
            },
          },
          {
            opcode: 'addThing',
            blockType: Scratch.BlockType.COMMAND,
            text: 'add a [COLOUR] [KIND] at x [F] y [L] height [Z]',
            arguments: {
              COLOUR: {type: Scratch.ArgumentType.STRING, menu: 'colours',
                       defaultValue: 'normal'},
              KIND: {type: Scratch.ArgumentType.STRING, menu: 'kinds',
                     defaultValue: 'block'},
              F: {type: Scratch.ArgumentType.NUMBER, defaultValue: 4},
              L: {type: Scratch.ArgumentType.NUMBER, defaultValue: 1},
              Z: {type: Scratch.ArgumentType.NUMBER, defaultValue: 0},
            },
          },
          {
            opcode: 'moveThing',
            blockType: Scratch.BlockType.COMMAND,
            text: 'move the [THING] to x [F] y [L]',
            arguments: {
              THING: {type: Scratch.ArgumentType.STRING, menu: 'things'},
              F: {type: Scratch.ArgumentType.NUMBER, defaultValue: 4},
              L: {type: Scratch.ArgumentType.NUMBER, defaultValue: 0},
            },
          },
          {
            opcode: 'colourThing',
            blockType: Scratch.BlockType.COMMAND,
            text: 'make the [THING] colour [COLOUR]',
            arguments: {
              THING: {type: Scratch.ArgumentType.STRING, menu: 'things'},
              COLOUR: {type: Scratch.ArgumentType.COLOR, defaultValue: '#9933cc'},
            },
          },
          {
            opcode: 'removeThing',
            blockType: Scratch.BlockType.COMMAND,
            text: 'remove the [THING]',
            arguments: {
              THING: {type: Scratch.ArgumentType.STRING, menu: 'things'},
            },
          },
          {
            opcode: 'lastAdded',
            blockType: Scratch.BlockType.REPORTER,
            text: 'the last thing added',
          },
          {
            opcode: 'restartScene',
            blockType: Scratch.BlockType.COMMAND,
            text: 'start the scene over',
          },
          {blockType: Scratch.BlockType.LABEL, text: 'Station'},
          {
            opcode: 'say',
            blockType: Scratch.BlockType.COMMAND,
            text: 'say [TEXT] out loud',
            arguments: {
              TEXT: {type: Scratch.ArgumentType.STRING, menu: 'phrases',
                     defaultValue: 'Hello!'},
            },
          },
          {
            // Only once a grown-up has let the station say typed words
            // (D-068); the bridge filters them, and refuses them otherwise.
            opcode: 'sayTyped',
            blockType: Scratch.BlockType.COMMAND,
            text: 'say my own words [TEXT] out loud',
            hideFromPalette: !typing,
            arguments: {
              TEXT: {type: Scratch.ArgumentType.STRING, defaultValue: 'Hello!'},
            },
          },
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
            text: 'tool [AXIS]',
            arguments: {
              AXIS: {type: Scratch.ArgumentType.STRING, menu: 'axes',
                     defaultValue: 'up'},
            },
          },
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
          // Shown as x, y and z; the values stay the words, so a saved
          // program still reads the same axis.
          axes: {
            acceptReporters: false,
            items: [{text: 'x', value: 'forward'}, {text: 'y', value: 'left'},
                    {text: 'z', value: 'up'}],
          },
          show: {
            acceptReporters: false,
            items: ['show', 'hide'],
          },
          pointing: {
            acceptReporters: false,
            items: ['down', 'level', 'free'],
          },
          speeds: {
            acceptReporters: false,
            items: ['slow', 'normal', 'fast', 'fastest'],
          },
          things: {
            acceptReporters: true,
            items: 'thingMenu',
          },
          backgrounds: {
            acceptReporters: false,
            items: [{text: 'plain', value: 'plain'}, {text: 'space', value: 'space'},
                    {text: 'the Moon', value: 'moon'}, {text: 'Mars', value: 'mars'},
                    {text: 'Earth', value: 'earth'},
                    {text: 'a spaceship bay', value: 'bay'}],
          },
          skyGround: {
            acceptReporters: false,
            items: ['sky', 'ground'],
          },
          lights: {
            acceptReporters: false,
            items: ['day', 'sunset', 'night', 'dark'],
          },
          onOff: {
            acceptReporters: false,
            items: ['on', 'off'],
          },
          tools: {
            acceptReporters: false,
            items: ['gripper', 'digger', 'magnet', 'nothing'],
          },
          colours: {
            acceptReporters: true,
            items: ['normal', 'red', 'orange', 'yellow', 'green', 'blue', 'purple',
                    'pink', 'white', 'black', 'grey'],
          },
          // What the open mission offers first, then the everyday things
          // (arm_gazebo's config/things.yaml, through the bridge).
          kinds: {
            acceptReporters: true,
            items: 'kindMenu',
          },
          // The station's own phrases, from the bridge (D-068).
          phrases: {
            acceptReporters: true,
            items: 'phraseMenu',
          },
        },
      };
    }

    phraseMenu() {
      return phrases.slice();
    }

    thingMenu() {
      return thingItems();
    }

    kindMenu() {
      const kinds = scene && scene.kinds && scene.kinds.length ? scene.kinds
        : allKinds.length ? allKinds
        : [{name: 'block', label: 'block'}, {name: 'ball', label: 'ball'},
           {name: 'crate', label: 'crate'}, {name: 'stand', label: 'stand'},
           {name: 'pad', label: 'pad'}];
      return kinds.map((k) => ({text: k.label, value: k.name}));
    }

    move(args, util) {
      return send({do: 'move', direction: String(args.DIRECTION),
                   squares: Scratch.Cast.toNumber(args.N)})
        .then((reply) => finish(util, reply));
    }

    moveTo(args, util) {
      return send({do: 'to', x: Scratch.Cast.toNumber(args.F),
                   y: Scratch.Cast.toNumber(args.L),
                   z: Scratch.Cast.toNumber(args.U)})
        .then((reply) => finish(util, reply));
    }

    moveAbove(args, util) {
      return send({do: 'above', thing: String(args.THING)})
        .then((reply) => finish(util, reply));
    }

    moveDown(args, util) {
      return send({do: 'down_until'}).then((reply) => finish(util, reply));
    }

    point(args, util) {
      return send({do: 'point', to: String(args.TO)})
        .then((reply) => finish(util, reply));
    }

    speed(args, util) {
      return send({do: 'speed', to: String(args.SPEED)})
        .then((reply) => finish(util, reply));
    }

    gripper(args, util) {
      return send({do: 'gripper', to: String(args.TO)})
        .then((reply) => finish(util, reply));
    }

    useTool(args, util) {
      return send({do: 'tool', to: String(args.TOOL)})
        .then((reply) => finish(util, reply));
    }

    magnet(args, util) {
      return send({do: 'magnet', to: String(args.ON)})
        .then((reply) => finish(util, reply));
    }

    magnetOn() {
      return magnetState === true;
    }

    toolName() {
      return TOOL_NAMES[flown] || '';
    }

    home(args, util) {
      return send({do: 'home'}).then((reply) => finish(util, reply));
    }

    isHolding() {
      return !!(scene && scene.held);
    }

    holding() {
      const held = scene && scene.held ? findThing(scene.held) : null;
      return held ? held.label : '';
    }

    whenGoal() {
      return !!(scene && scene.goal_met);
    }

    goalMet() {
      return !!(scene && scene.goal_met);
    }

    towerHeight() {
      return scene && scene.tower ? scene.tower.length : 0;
    }

    // Where a thing in the simulation is from the arm's base, in squares:
    // its middle, and z up from the floor.
    thingAt(args) {
      const thing = findThing(args.THING);
      const i = AXIS_NAMES.indexOf(String(args.AXIS));
      if (!thing || i < 0) return '';
      return inSquares(thing.centre[i] - (i === 2 ? floorZ() : 0));
    }

    // The simulation's world: twin_scene's SimEdit, through the bridge.
    // The arm's own invisible walls (teleop's enclosure), not just their
    // drawing: the CONTROLS' Invisible walls button. Their drawing in the
    // simulation goes and comes with them, as walls drawn where nothing
    // stops the arm would mislead (cartesian_teleop's _set_enclosure).
    invisibleWalls(args, util) {
      const on = String(args.ON) !== 'off';
      return send({do: 'walls', on}).then((reply) => {
        if (!reply.ok) return finish(util, reply);
        if (!scene) return undefined;
        return send({do: 'sim', action: 'walls', on}).then(() => undefined);
      });
    }

    sim(util, request) {
      request.do = 'sim';
      return send(request).then((reply) => {
        if (reply.ok && reply.name) lastAdded = reply.name;
        finish(util, reply);
      });
    }

    background(args, util) {
      return this.sim(util, {action: 'background', to: String(args.TO)});
    }

    skyColour(args, util) {
      return this.sim(util, {action: String(args.WHICH) === 'ground' ? 'ground' : 'sky',
                             colour: String(args.COLOUR)});
    }

    light(args, util) {
      return this.sim(util, {action: 'light', to: String(args.TO)});
    }

    lightColour(args, util) {
      return this.sim(util, {action: 'light', to: 'colour', colour: String(args.COLOUR)});
    }

    walls(args, util) {
      return this.sim(util, {action: 'walls', on: String(args.SHOW) !== 'hide'});
    }

    grid(args, util) {
      return this.sim(util, {action: 'grid', on: String(args.SHOW) !== 'hide'});
    }

    flashlight(args, util) {
      return this.sim(util, {action: 'flashlight', on: String(args.ON) === 'on'});
    }

    addThing(args, util) {
      return this.sim(util, {action: 'add', kind: String(args.KIND),
                             colour: String(args.COLOUR),
                             x: Scratch.Cast.toNumber(args.F),
                             y: Scratch.Cast.toNumber(args.L),
                             z: Scratch.Cast.toNumber(args.Z)});
    }

    moveThing(args, util) {
      return this.sim(util, {action: 'move', thing: String(args.THING),
                             x: Scratch.Cast.toNumber(args.F),
                             y: Scratch.Cast.toNumber(args.L)});
    }

    colourThing(args, util) {
      return this.sim(util, {action: 'colour', thing: String(args.THING),
                             colour: String(args.COLOUR)});
    }

    removeThing(args, util) {
      return this.sim(util, {action: 'remove', thing: String(args.THING)});
    }

    lastAdded() {
      return lastAdded;
    }

    restartScene(args, util) {
      return this.sim(util, {action: 'restart'});
    }

    resetScene(args, util) {
      return send({do: 'reset'}).then((reply) => finish(util, reply));
    }

    say(args, util) {
      return send({do: 'say', text: String(args.TEXT)})
        .then((reply) => finish(util, reply));
    }

    sayTyped(args, util) {
      return this.say(args, util);
    }

    isReady() {
      return ready;
    }

    said() {
      return message;
    }

    // Where the tool point is from the base, in squares: x, y or z, z up
    // from the floor.
    tool(args) {
      const i = AXIS_NAMES.indexOf(String(args.AXIS));
      if (i < 0 || !arm || !arm.tool) return '';
      return inSquares(arm.tool[i] - (i === 2 ? floorZ() : 0));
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

  // No Looks blocks while the Stage is selected (the user, 2026-11-02:
  // they "do not seem to apply"). The Stage's Looks change its backdrop,
  // which the arm's picture covers, so they seemed to do nothing; Motion is
  // already absent there, the reason the programs live on the Stage
  // (blocks/starter.py). TurboWarp builds the block list in its GUI, out of
  // an extension's reach, but hands an unsandboxed one its block editor
  // (Scratch.gui.getBlockly), and every change of the list goes through
  // that editor's updateToolbox: the Looks category is cut out there. A
  // sprite a student adds keeps its Looks.
  const LOOKS_CATEGORY = /<category\b[^>]*\bid="looks"[\s\S]*?<\/category>/;
  function withoutLooks(tree) {
    if (typeof tree === 'string') return tree.replace(LOOKS_CATEGORY, '');
    if (!tree || !tree.querySelectorAll) return tree;
    const copy = tree.cloneNode(true);
    for (const category of Array.from(copy.querySelectorAll('category'))) {
      if (category.getAttribute('id') === 'looks') category.parentNode.removeChild(category);
    }
    return copy;
  }
  function hideStageLooks(blockly) {
    const Workspace = blockly && blockly.WorkspaceSvg;
    if (!Workspace || Workspace.prototype.armStageLooksHidden) return;
    const update = Workspace.prototype.updateToolbox;
    Workspace.prototype.updateToolbox = function (tree) {
      const target = Scratch.vm.editingTarget;
      return update.call(this, target && target.isStage ? withoutLooks(tree) : tree);
    };
    Workspace.prototype.armStageLooksHidden = true;
    // The list already drawn, once more through the cut.
    const workspace = blockly.getMainWorkspace && blockly.getMainWorkspace();
    if (workspace && workspace.toolbox_ && workspace.options.languageTree) {
      workspace.updateToolbox(workspace.options.languageTree);
    }
  }
  if (Scratch.gui && Scratch.gui.getBlockly) {
    Scratch.gui.getBlockly().then(hideStageLooks).catch(() => {});
  }

  // The blocks in groups, each its own colour in the block list (the
  // operator, 2026-10-29: "all dumped at the bottom in a single color").
  // One file registers them all, and TurboWarp loads the file once
  // (extension-manager's isExtensionURLLoaded). Each group's id prefixes its
  // blocks' opcodes, so a program saved before the split loses the
  // blocks that moved out of 'armblocks'.
  const GROUPS = [
    {id: EXTENSION_ID, name: 'Arm', colours: ['#3d7fd6', '#2f69b8', '#1e4f99'],
     items: ['move', 'moveTo', 'moveAbove', 'moveDown', 'point', 'home', 'speed',
             'Where the arm is', 'tool', 'isReady', 'said', 'showPicture']},
    {id: 'armgripper', name: 'Tool', colours: ['#e08a2c', '#c27420', '#9c5c14'],
     items: ['useTool', 'toolName', 'gripper', 'magnet', 'magnetOn', 'isHolding',
             'holding']},
    {id: 'armthings', name: 'Things', colours: ['#2e9e5b', '#23854b', '#18693a'],
     items: ['addThing', 'moveThing', 'colourThing', 'removeThing', 'lastAdded',
             'thingAt']},
    {id: 'armworld', name: 'World', colours: ['#8458c9', '#6f45b0', '#56338e'],
     items: ['background', 'skyColour', 'light', 'lightColour', 'flashlight',
             'Walls and grid', 'walls', 'invisibleWalls', 'grid', 'restartScene']},
    {id: 'armmission', name: 'Mission', colours: ['#c9518f', '#ad4079', '#8a2f5f'],
     items: ['whenGoal', 'goalMet', 'towerHeight', 'resetScene', 'say', 'sayTyped']},
  ];
  const GROUP_IDS = GROUPS.map((g) => g.id);

  class ArmGroup extends ArmBlocks {
    constructor(group) {
      super();
      this.group = group;
    }

    getInfo() {
      const all = this.allInfo();
      const byOpcode = new Map(all.blocks.filter((b) => b.opcode).map((b) => [b.opcode, b]));
      const [color1, color2, color3] = this.group.colours;
      return {
        id: this.group.id, name: this.group.name, color1, color2, color3,
        blocks: this.group.items.map((item) => byOpcode.get(item)
          || {blockType: Scratch.BlockType.LABEL, text: item}),
        menus: all.menus,
      };
    }
  }

  // `api` is the run's own Scratch: TurboWarp gives each run one, and the
  // first run's stops taking registrations once that run has loaded.
  const registered = new Set();
  function register(wanted, api) {
    for (const group of GROUPS) {
      if (wanted ? !wanted.includes(group.id) : registered.has(group.id)) continue;
      registered.add(group.id);
      api.extensions.register(new ArmGroup(group));
    }
  }
  window.armBlocksCore = {register};

  connect();
  register(asked, Scratch);
  picture.checkProject();
})(Scratch);
