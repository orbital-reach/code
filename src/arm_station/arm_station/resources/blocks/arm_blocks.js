// The station's Scratch blocks (D-050), for TurboWarp Desktop.
//
// Load it as a custom extension, from this file, and allow it to run
// WITHOUT the sandbox: it needs Scratch.vm to hear the stop sign. It talks
// to the station's block_bridge over a WebSocket on 127.0.0.1:9300 and
// nowhere else (docs/block-coding.md; the protocol is in
// arm_station/blocks/node.py's docstring).
//
// Each command block waits until the arm has finished, because a block
// that returns a Promise holds its script until it resolves. A block that
// cannot finish makes the sprite say why and stops the program.
(function (Scratch) {
  'use strict';
  if (!Scratch.extensions.unsandboxed) {
    throw new Error('The arm blocks must run without the sandbox.');
  }

  const URL = 'ws://127.0.0.1:9300';
  const RETRY_MS = 2000;

  let socket = null;
  let nextId = 1;
  const waiting = new Map();   // request id -> resolve(reply)
  let ready = false;
  let message = 'Not connected to the station.';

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
      if (reply.status) {
        ready = !!reply.status.ready;
        message = reply.status.said;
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
      message = 'Not connected to the station.';
      for (const resolve of waiting.values()) {
        resolve({ok: false, said: 'The station stopped answering.'});
      }
      waiting.clear();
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

  // A block that failed: the sprite says why, and the program stops there.
  function finish(util, reply) {
    if (reply.ok) return;
    Scratch.vm.runtime.emit('SAY', util.target, 'say', reply.said);
    Scratch.vm.runtime.stopAll();
  }

  class ArmBlocks {
    getInfo() {
      return {
        id: 'armblocks',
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
  }

  // The stop sign: the arm lets go at once.
  Scratch.vm.runtime.on('PROJECT_STOP_ALL', () => {
    if (socket !== null && socket.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({do: 'stop'}));
    }
  });

  connect();
  Scratch.extensions.register(new ArmBlocks());
})(Scratch);
