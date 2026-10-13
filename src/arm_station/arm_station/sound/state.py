"""What the sound node reports on /station/sound/state (D-033). One word.

    NO_VOICE   nothing to read aloud with; music may still play
    READY      the voice is there and quiet
    SPEAKING   the voice is reading a page now

The speaker buttons are drawn from this alone, never from the click, like
every other station button: shown on READY and SPEAKING, and a STOP button
on SPEAKING. No sound node at all (no ROS, or a machine that does not start
one) is the same as NO_VOICE: no buttons.
"""

NO_VOICE = 'NO_VOICE'
READY = 'READY'
SPEAKING = 'SPEAKING'

STATES = (NO_VOICE, READY, SPEAKING)

# The states in which a speaker button is worth showing.
VOICE_STATES = (READY, SPEAKING)
