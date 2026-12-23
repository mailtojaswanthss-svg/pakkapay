"""What the voice says, scene by scene. `{name}` marks the word where a picture changes."""

import re

# (scene, recording in out/voice, text). The text is exactly what was recorded, and the scenes
# that share a recording are in the order they were said.
SCENES: list[tuple[str, str, str]] = [
    (
        "hook",
        "main",
        "This is {name}PakkaPay. {app}I built it to {check}check every supplier bill "
        "{leaves}before the money leaves.",
    ),
    (
        "why",
        "main",
        "Say you pay a supplier {gst}₹18,000 in GST. {back}You get that back, but only if they "
        "{report}report the bill. If they {dont}don't, it's {gone}gone.",
    ),
    (
        "match",
        "calm",
        "{hand}Today, finance teams check this by hand. Every {month}month, the GST portal gives "
        "you a {list}list of the bills your suppliers reported. PakkaPay {compares}compares that "
        "list with your own books, line by line. Then each bill gets one of {three}three answers. "
        "{full}Pay in full. {hold}Hold the GST. Or {stop}stop, and ask a person.",
    ),
    (
        "split",
        "main",
        "So PakkaPay {pays}pays for the goods now, and {holds}holds just the GST that's at "
        "{risk}risk.",
    ),
    (
        "wall",
        "main",
        "Here's a demo company with {all}200 invoices. It's {holding}holding ₹2.6 lakh on 30 of "
        "them, and it {stopped}stopped 24 more, like {twice}duplicates and {wrong}wrong GST "
        "numbers.",
    ),
    (
        "ai",
        "main",
        "{rules}Rules handle most bills. When one's {unclear}unclear, {ai}AI suggests an answer, "
        "and plain {code}code checks it. This one {passed}passed all 10 checks. This one "
        "{failed}didn't, so it goes to a {person}person.",
    ),
    (
        "limits",
        "calm",
        "The AI can only {read}read. It can't {approve}approve, and it can't {pay}pay. The "
        "{code}checks are ordinary code. They confirm the {real}bill is real, the "
        "{supplier}supplier is right, and the {amounts}amounts add up.",
    ),
    (
        "approve",
        "main",
        "{nothing}Nothing gets paid without a person's {approval}approval. And {big}big payments "
        "need {two}two.",
    ),
    (
        "key",
        "calm",
        "The {worst}worst mistake would be paying twice. So every payment gets its {own}own key, "
        "and one key {once}pays only once.",
    ),
    (
        "bank",
        "main",
        "If the bank goes {quiet}quiet mid-payment, the {next}next run {looks}looks that payment "
        "up first. If it {went}went through, it's {never}never sent again. If it {didnt}didn't, "
        "it {goes}goes out then.",
    ),
    (
        "crash",
        "main",
        "I {crashed}crashed it on purpose, across {hundred}100 test runs. {zero}Nothing was paid "
        "twice.",
    ),
    (
        "later",
        "main",
        "A {month}month later, it {again}checks the held GST again. {clear}15 bills are clear, so "
        "{ready}₹1.34 lakh is ready to approve.",
    ),
    (
        "score",
        "score",
        "On {unseen}200 invoices it had never seen, it got {right}198 right. One {slipped}slipped "
        "through: {early}₹8,834 of GST, paid too early.",
    ),
    (
        "learn",
        "calm",
        "{wrong}Here's what went wrong. That supplier charges the {same}same price every time, and "
        "the AI matched a {different}different bill. The {rules}rules alone also got 198, and let "
        "nothing slip. I've {fixed}fixed that check, and tested {again}again. This time "
        "{nothing}nothing slipped through, but the {first}first score is the honest one.",
    ),
    (
        "next",
        "calm",
        "What I focused on is {proof}proof. Beside every payment, you can see why it was "
        "{paid}paid, {held}held, or {stopped}stopped. It runs on {made}made-up data today, and "
        "RazorpayX isn't {live}connected live yet. The {step}next step is to try it with "
        "one real business.",
    ),
    (
        "close",
        "main",
        "{suggests}AI suggests. {checks}Code checks. {decide}You decide. {logo}That's PakkaPay. "
        "Make it {pakka}pakka, before you pay.",
    ),
]

MARK = re.compile(r"\{(\w+)\}")


def plain(text: str) -> str:
    return MARK.sub("", text)


def cues(text: str) -> dict[str, int]:
    """Cue name -> index of the word it comes before."""
    return {m[1]: len(plain(text[: m.start()]).split()) for m in MARK.finditer(text)}


def captions(text: str) -> list[str]:
    """Subtitle lines: one sentence each, long ones split at a comma."""
    lines: list[str] = []
    for sentence in re.split(r"(?<=[.])\s+(?=[A-Z₹\d])", plain(text)):
        if len(sentence) > 62 and ", " in sentence:
            cut = min(
                (m.start() + 1 for m in re.finditer(r", ", sentence)),
                key=lambda n: abs(n - len(sentence) / 2),
            )
            lines += [sentence[:cut], sentence[cut:].strip()]
        else:
            lines.append(sentence)
    return lines
