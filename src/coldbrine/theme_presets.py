"""Built-in theme palettes.

This is the data half of the theme system — plain color values, no Qt
mechanism. theme.py owns applying a Theme at runtime (mutating the shared
QColor objects everything else imports); this file just says what the
built-in options are. Add a new palette by adding a new Theme to THEMES.

Three of these four (Abyssal Tide, Stormglass, Brackish Ember) were designed
by ChatGPT, given a spec of every color role's exact UI meaning and asked to
keep them dark/atmospheric/coastal but distinct from each other. Palette
values are its call; Claude verified real WCAG contrast ratios afterward
(see the note on TEXT_DISABLED below) and built the mechanism around them.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    id: str
    name: str

    # Base ramp — near-black to the palette's main color, in five steps.
    abyss: str
    canvas: str
    raised: str
    hairline: str
    panel: str  # the palette's "main color"

    # Structure
    bone: str
    smoke: str

    # Garden pops — each has exactly one meaning, reused across the whole UI.
    # See the handoff doc in chat for what each one drives; keeping them
    # semantically consistent across palettes is what lets a palette swap
    # be purely cosmetic instead of also changing what anything means.
    ion: str      # pivots, focus, "Posed" (pending Solve) timeline cells
    plasma: str   # selection, playhead, scoped-easing accent
    acid: str     # "Set" timeline cells
    gel: str      # length handles, primary action
    sheen: str    # hover / secondary highlight
    anchor: str   # anchor bones — the one deliberately warm/muted note

    # Text
    text: str
    text_muted: str
    text_disabled: str

    # Onion-skin ghost-frame tint. Independent roles (not forced aliases of
    # gel/sheen) per ChatGPT's review — a palette CAN give these their own
    # hex values if the derived defaults don't read well against its canvas.
    # None means "derive from gel/sheen", which is what all four built-ins
    # do today; nobody's picked bespoke ghost colors yet.
    onion_before: str | None = None
    onion_after: str | None = None

    def resolved_onion_before(self) -> str:
        return self.onion_before or self.gel

    def resolved_onion_after(self) -> str:
        return self.onion_after or self.sheen


THEMES: dict[str, Theme] = {
    "midnight_orchard": Theme(
        id="midnight_orchard",
        name="Midnight Orchard",
        abyss="#130717", canvas="#1D0D25", raised="#271035", hairline="#311145", panel="#3B1256",
        bone="#AE9AB9", smoke="#876B97",
        ion="#26E286", plasma="#A21E9F", acid="#5EEA6A", gel="#CB82C5", sheen="#97F0B6", anchor="#40671E",
        text="#F1E6EC", text_muted="#AE9AB9",
        # Bumped from ChatGPT-review-flagged #613E76 (1.75:1 against panel,
        # below any usable contrast floor) to #8F60AB (3.15:1) — same hue and
        # saturation, just enough lighter to actually read. This role was
        # previously dead code (theme.py defined it but nothing referenced
        # it; disabled buttons used text_muted instead) — now it's wired up
        # for real, so the value needed to actually hold up.
        text_disabled="#8F60AB",
    ),
    "abyssal_tide": Theme(
        id="abyssal_tide",
        name="Abyssal Tide",
        abyss="#050E16", canvas="#0A1923", raised="#102A35", hairline="#24404A", panel="#153844",
        bone="#83B8BD", smoke="#496A73",
        ion="#43E0D0", plasma="#FF5EAD", acid="#F4B942", gel="#7DFF8B", sheen="#91D6FF", anchor="#D48A65",
        text="#E6E3D9", text_muted="#9AB2B8",
        text_disabled="#64838D",  # bumped from #536D75 (2.27:1 vs panel) to 3.08:1
    ),
    "stormglass": Theme(
        id="stormglass",
        name="Stormglass",
        abyss="#0B0C18", canvas="#121729", raised="#1B2239", hairline="#35405B", panel="#252D48",
        bone="#A2B4CC", smoke="#5B6885",
        ion="#5CE1E6", plasma="#B77AFF", acid="#E8C56B", gel="#74F2B0", sheen="#B7C7FF", anchor="#D59A78",
        text="#E8E7EE", text_muted="#A4ABC3",
        text_disabled="#6D7794",  # bumped from #626B86 (2.27:1 vs panel) to 3.05:1
    ),
    "brackish_ember": Theme(
        id="brackish_ember",
        name="Brackish Ember",
        abyss="#0A1112", canvas="#101D1C", raised="#1C302D", hairline="#3A4D45", panel="#29423C",
        bone="#A6C1B4", smoke="#5D7970",
        ion="#62E6B7", plasma="#E16A9A", acid="#D9B65B", gel="#A9F06D", sheen="#A4D8D0", anchor="#D47C52",
        text="#E7E1D2", text_muted="#A6BDB4",
        text_disabled="#6E8E83",  # bumped from #617D73 (2.42:1 vs panel) to 3.02:1
    ),
}

DEFAULT_THEME_ID = "midnight_orchard"
