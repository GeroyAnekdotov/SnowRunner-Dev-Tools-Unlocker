"""Find and patch the SSL code for the campaign Dev Tools panel, its hotkey and the clock."""
from ssl_format import (
    HEADER, Bundle, block, insert, integer, locate, one, pb, require, rewrite, unique,
)

# VM operations and calling convention. Game-specific operands come from SSL metadata.
PUSH, POP, SELF, GLOBAL = (1, 1), (2, 0), (7, 0), (8, 0)
TRUE, FALSE, NOT = (5, 1), (5, 0), (27, 0)
EQ, NE = (48, 7), (48, 8)
RETURN = (19, 1)


def labels(seq, start=0):
    """Turn named jump targets into instruction positions within the destination method."""
    positions = {}
    code = []
    for item in seq:
        if isinstance(item, str):
            require(item not in positions, item)
            positions[item] = start + len(code)
        else:
            code.append(item)
    return [(op, positions[arg] if isinstance(arg, str) else arg) for op, arg in code]


def string_const(index):
    """Build an SSL string constant that points into the module's string table."""
    return integer(1, 4) + integer(5, index)


def call(slot, receiver):
    """Build a no-argument call that leaves its result on the stack."""
    return [PUSH, *receiver, (4, 0), (13, slot)]


def invoke(receiver, slot, *args):
    """Build a method call with arguments and discard its return value."""
    return [PUSH, *args, *receiver, (4, len(args)), (13, slot), POP]


class Plan:
    def __init__(self, bundle):
        """Resolve the game's symbols, look for an existing patch and check the input binding."""
        self.b = bundle
        owner = bundle.owner
        self.single = owner("GameModeSingle")
        self.base = owner("GameModeBase")
        self.explore = owner("ExploringController")
        self.panel = owner("PolygonMenuController")
        self.session = owner("GameSession")
        self.settings = owner("UserSettings")
        self.get_session = self.single.global_id("GetCurrentGameSession")
        self.pc = self.base.global_id("IsPC")
        self.get_engine = self.explore.global_id("GetGameEngine")
        self.mode = self.base.checked_call("GetType")
        enum = owner("GameModeType").member("BASE")
        self.base_value = one(pb(one(enum, 5)), 2)
        require(self.single.method("GetType").ops == [(4, self.base_value), (18, 1)],
                "Single-player mode no longer matches BASE")
        self.flag = self.single.field("enableDevMenu")
        self.controller = self.single.field("polygonMenu")
        self.world = self.session.checked_call("GetWorldId")
        self.multi = self.session.checked_call("IsMultiplayer")
        self.user = call(self.explore.global_id("GetAppMode"), [GLOBAL])
        self.user = call(owner("ApplicationMode").checked_call("GetUserSystem"), self.user)
        self.user = call(owner("Mr2UserSystem").checked_call("GetUserSettings"), self.user)
        self.hidden = call(self.settings.checked_call("GetIsPolygonToolHidden"), self.user)
        self.toggle = invoke(self.user, self.settings.checked_call("TogglePolygonToolHidden"))
        self.marked = b"devClockFrozen" in self.explore.strings
        self.writes = []
        self.check_input()

    def check_input(self):
        """Confirm that HidePolygonTool still calls the expected handler when Tools are available."""
        subscribe = self.explore.method("Subscribe")
        key = subscribe.literal("HidePolygonTool")
        gate = self.base.checked_call("IsPolygonToolAvailable")
        handler = self.explore.checked_call("TooglePolygonToolVisible")
        ops = subscribe.ops
        start = locate(ops, [(13, gate), (22, None), PUSH, (6, key)], "H subscription")
        end = ops[start+1][1]
        locate(ops[start:end], [(4, handler), SELF, (20, None), (16, None), POP], "H callback")

    def update(self, method, code, extra=()):
        """Save a method on a fresh install or compare it with the expected patch on verification."""
        if self.marked:
            require(method.ops == code, f"Incomplete installation: {method.name}")
        else:
            raw = method.save(code, extra)
            self.writes.append((method.cls.name, method.name, raw))

    def initialize(self):
        """Reuse the game's controller constructor in the standard campaign branch."""
        m = self.single.method("Init")
        ops = m.ops
        world = unique((i for i, v in enumerate(m.args, 1) if v == b"worldId"), "worldId")
        dev = unique((i for i, v in enumerate(m.args, 1) if v == b"enableDevTools"), "enableDevTools")
        guard = [(7, world), (6, m.literal("vanilla")), NE, (22, None)]
        store = [SELF, (60, self.flag), POP]
        guard_pc = locate(ops, guard + [(7, dev)] + store, "world selection")
        vanilla = ops[guard_pc + len(guard) - 1][1]
        tutorial = self.single.field("customScenarioTutorial")
        end_tutorial = invoke([SELF, (10, tutorial)], self.b.owner("TutorialSystem").checked_call("Terminate"))
        require(0 < vanilla < len(ops) and ops[vanilla-1][0] == 26 and
                ops[vanilla:vanilla+len(end_tutorial)] == end_tutorial, "Unexpected vanilla path")
        pos = vanilla + len(end_tutorial)
        template = [(7, dev), (22, None), PUSH, (57, None), (4, 0), (58, None),
                    SELF, (60, self.controller), POP]
        start = locate(ops, template, "conditional controller constructor")
        factory = ops[start+2:start+len(template)]
        require(guard_pc < start < vanilla and ops[start+1][1] == start+len(template)
                and factory[1][1] == factory[3][1], "Unexpected constructor flow")
        literal = pb(m.constants[factory[1][1]])
        require(one(literal, 1) == 5, "Not a typed constructor")
        dtype = pb(self.single.data[5][one(literal, 6)])
        imported = pb(one(self.single.data, 4))[1][one(pb(one(dtype, 9)), 1)]
        require(self.single.strings[one(pb(imported), 1)] == b"PolygonMenuController",
                "Wrong constructor type")
        extra = [TRUE, *store, *factory]
        join = pos + (len(extra) if self.marked else 0)
        require(ops[vanilla-1][1] == join, "Unexpected vanilla join or earlier patch")
        if self.marked:
            require(ops[pos:join] == extra, "Incomplete vanilla initialization")
        else:
            self.update(m, insert(ops, pos, extra))

    def availability(self):
        """Allow Tools in the standard single-player campaign while retaining the PC check."""
        m = self.base.method("IsPolygonToolAvailable")
        original = m.ops
        # Derive the session local from the null check. Retain the game's own PC test.
        prefix = call(self.base.global_id("GetCurrentGameSession"), [GLOBAL])
        stub = prefix + [(59, None), POP, (7, None), (3, 0), EQ, (22, None), FALSE, (18, 1)]
        start = locate(original, stub, "session null guard")
        pos = start + len(stub)
        local = original[start+len(prefix)][1]
        require(local < 0 and original[start+len(prefix)+2] == (7, local)
                and original[pos-3] == (22, pos), "Session local or null branch changed")
        session = [(7, local)]
        dev = call(self.session.checked_call("IsDevToolsEnabled"), session)
        pc = call(self.pc, [GLOBAL])
        old = labels([*dev, (24, "return"), POP, *pc, "return", (18, 1)], pos)
        if not self.marked:
            require(original[pos:] == old, "Unknown availability logic")
        vanilla = self.base.method("InitGameModeBase")
        literal = vanilla.constants[vanilla.literal("vanilla")]
        idx = m.literal("vanilla") if self.marked else len(m.constants)
        new = labels([
            *call(self.multi, session), NOT, (22, "original"),
            *call(self.mode, [SELF]), (4, self.base_value), EQ, (22, "original"),
            *call(self.world, session), (6, idx), EQ, (22, "original"), (26, "pc"),
            "original", *dev, (24, "return"), POP, "pc", *pc, "return", (18, 1)
        ], pos)
        self.update(m, original[:pos]+new, [literal])

    def hide_on_load(self):
        """Start each campaign map with the panel hidden and its controller listening for input."""
        m = self.single.method("HandlePlayableLevelLoad")
        session = call(self.get_session, [GLOBAL])
        event = call(self.session.checked_call("GetGlobalEventManager"), session)
        controller = [SELF, (10, self.controller)]
        enable = [PUSH, *event, *controller, (4, 1), (13, self.panel.checked_call("Enable", 1)), POP]
        anchor = [SELF, (10, self.flag), (22, None), *enable]
        start = locate(m.ops, anchor, "panel enable")
        pos = start + len(anchor)
        init = self.single.method("Init")
        literal = init.constants[init.literal("vanilla")]
        idx = m.literal("vanilla") if self.marked else len(m.constants)
        replay = invoke(controller, self.panel.checked_call("HandlePolygonToolHiddenSwitched", 1), TRUE)
        extra = labels([*call(self.world, session), (6, idx), EQ, (22, "end"),
                        *self.hidden, (22, "toggle"), *replay, (26, "end"),
                        "toggle", *self.toggle, "end"], pos)
        require(m.ops[pos-len(enable)-1][1] == pos + (len(extra) if self.marked else 0),
                "Unknown panel enable branch")
        if self.marked:
            require(m.ops[pos:pos+len(extra)] == extra, "Incomplete panel handling")
        else:
            self.update(m, insert(m.ops, pos, extra), [literal])

    def clock_field(self):
        """Find or add a temporary flag that tracks whether the day and night cycle is frozen."""
        cls = self.explore
        if self.marked:
            return cls.field("devClockFrozen")
        # Use the same non-persistent bool descriptor as isSubscribed.
        cls.field("isSubscribed")
        template = cls.member("isSubscribed")
        index = max(one(m, 2) for m in cls.members) + 1
        members = pb(cls.definition)[3]
        require(set(template) == {1, 2, 3, 7, 8} and template[7] == [b""], "Bool layout")
        dtype = pb(cls.data[5][one(pb(one(template, 8)), 1)])
        require(one(dtype, 1) == 3 and one(dtype, 2) == 4, "Expected bool")
        field = (integer(1, len(cls.strings)) + integer(2, index) + integer(3, one(template, 3))
                 + block(7, b"") + block(8, one(template, 8)))
        new = rewrite(cls.definition, 3, members[-1], block(3, members[-1]) + block(3, field))
        require(len(cls.data[7]) == 1, "Ambiguous controller class layout")
        cls.replace(7, cls.definition, block(6, b"devClockFrozen") + block(6, b"vanilla") + block(7, new))
        return index

    def clock(self):
        """Add the clutch shortcut and preserve the selected time when the player hides Tools."""
        cls = self.explore
        field = self.clock_field()
        hotkey = cls.method("TooglePolygonToolVisible")
        term = cls.method("Terminate")
        if not self.marked:
            require(hotkey.ops == self.toggle + [RETURN] and not hotkey.constants,
                    "Unknown H handler")
        session = [SELF, (10, cls.field("gameSession"))]
        engine = call(self.get_engine, [GLOBAL])
        owner = self.b.owner
        game = owner("Game")
        time = game.field("dayTime")
        clutch = call(self.session.checked_call("GetTrucksManager"), session)
        clutch = call(owner("TrucksManager").checked_call("GetTruckInputsController"), clutch)
        clutch = call(owner("TruckInputController").checked_call("IsClutchPressed"), clutch)
        locate(cls.method("TooglePlayerProfile").ops, clutch, "clutch query")
        difficulty = call(self.session.checked_call("GetGameDifficultyManager"), session)
        day = call(owner("GameDifficultyManager").checked_call("GetTimeSettingsDay"), difficulty)
        night = call(owner("GameDifficultyManager").checked_call("GetTimeSettingsNight"), difficulty)
        factors = game.checked_call("SetTimeFactors", 2)
        resume = [PUSH, *night, *day, *engine, (4, 2), (13, factors), POP, FALSE, SELF, (60, field), POP]
        literal = len(cls.strings)+1 if not self.marked else unique(
            (j for j, v in enumerate(cls.strings) if v == b"devClockFrozen"), "clock flag") + 1
        constants = [string_const(literal), integer(1, 3) + b"\x25\x00\x00\x00\x00"]
        if self.marked:
            require(hotkey.constants == constants and cls.strings[literal] == b"vanilla", "Clock literals")
        world, zero = [(6, i) for i, _ in enumerate(constants)]
        freeze = [*invoke(engine, factors, zero, zero), TRUE, SELF, (60, field), POP]
        # One scratch local for the time immediately before hiding the panel.
        new = labels([
            PUSH, *call(self.multi, session), NOT, (22, "normal"),
            *call(self.mode, call(self.session.checked_call("GetGameMode"), session)),
            (4, self.base_value), EQ, (22, "normal"),
            *call(self.world, session), world, EQ, (22, "normal"),
            *clutch, (22, "panel"), SELF, (10, field), (22, "freeze"),
            *resume, RETURN, "freeze", *freeze, RETURN,
            "panel", *self.hidden, (22, "closing"), "normal", *self.toggle, RETURN,
            "closing", *engine, (10, time), (59, -1), POP, *self.toggle,
            (7, -1), *engine, (10, time), NE, (22, "done"),
            (7, -1), *engine, (60, time), POP, "done", RETURN
        ])
        self.update(hotkey, new, constants)
        prefix = labels([SELF, (10, field), (22, "original"), *resume, "original"])
        rest = term.ops[len(prefix):] if self.marked else term.ops
        unsub = invoke([SELF], cls.checked_call("Unsubscribe"))
        require(rest[:len(unsub)] == unsub and not any(22 <= op <= 26 for op, _ in rest)
                and rest[-1] == RETURN, "Unknown termination logic")
        self.update(term, prefix+rest)

    def run(self):
        """Apply the edits and recheck the rebuilt bundle, or verify an existing installation."""
        self.initialize()
        self.availability()
        self.hide_on_load()
        self.clock()
        if self.marked:
            return None
        result = self.b.render()
        verified = Plan(Bundle(result))
        require(verified.marked and verified.run() is None, "Patch recognition failed")
        for module, name, raw in self.writes:
            require(raw in pb(verified.b.modules[module][HEADER.size:])[8], f"Lost update: {name}")
        return result


def transform(data):
    """Process a Release bundle and return its patched bytes or None if already patched."""
    return Plan(Bundle(data)).run()
