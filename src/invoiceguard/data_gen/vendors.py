"""The buyer and its vendors, with valid GSTINs and an invoice-number style each."""

import random
from dataclasses import dataclass, field

from faker import Faker

from invoiceguard.data_gen.numbers import N_STYLES, financial_year, format_number
from invoiceguard.domain import Buyer, Vendor
from invoiceguard.rules.gstin import make_gstin, random_pan

BUYER_NAME = "Demo Buyer Industries Pvt Ltd"
NAME_SUFFIXES = (
    "Traders",
    "Industries",
    "Enterprises",
    "Supplies",
    "Electricals",
    "Steel Works",
    "Packaging",
    "Office Solutions",
)
FIRST_SERIAL_MAX = 400  # vendors start their serial numbers somewhere in 1..400


@dataclass(frozen=True)
class FixedPrice:
    """A supply contract: every invoice carries this HSN code and taxable value."""

    hsn: str
    taxable_paise: int


@dataclass
class VendorProfile:
    """A vendor plus the generator-only details of how it numbers invoices."""

    vendor: Vendor
    prefix: str
    style: int
    next_serial: int
    issued: set[str] = field(default_factory=set)
    next_note_serial: int = 1
    fixed_price: FixedPrice | None = None

    def new_number(self, period: str) -> str:
        number = format_number(self.style, self.prefix, self.next_serial, financial_year(period))
        self.next_serial += 1
        self.issued.add(number)
        return number

    def upcoming(self, period: str, count: int) -> set[str]:
        """The next `count` numbers this vendor will issue, without issuing them."""
        fy = financial_year(period)
        return {
            format_number(self.style, self.prefix, serial, fy)
            for serial in range(self.next_serial, self.next_serial + count)
        }

    def new_credit_note_number(self, period: str) -> str:
        number = f"CN/{financial_year(period)}/{self.next_note_serial:04d}"
        self.next_note_serial += 1
        return number


def _prefix(name: str) -> str:
    initials = "".join(word[0] for word in name.split() if word[0].isalpha()).upper()
    return (initials + "XX")[:3]


def make_buyer(rng: random.Random, state_code: str) -> Buyer:
    pan = random_pan(rng, "C", BUYER_NAME[0])
    return Buyer(name=BUYER_NAME, gstin=make_gstin(state_code, pan), state_code=state_code)


def make_vendors(
    rng: random.Random,
    fake: Faker,
    n: int,
    buyer_state: str,
    other_states: list[str],
    intra_state_share: float,
) -> list[VendorProfile]:
    profiles: list[VendorProfile] = []
    used_names: set[str] = set()
    used_gstins: set[str] = set()
    for i in range(n):
        while True:
            name = f"{fake.last_name()} {rng.choice(NAME_SUFFIXES)}"
            is_company = rng.random() < 0.5
            if is_company:
                name += " Pvt Ltd"
            if name not in used_names:
                used_names.add(name)
                break
        state = buyer_state if rng.random() < intra_state_share else rng.choice(other_states)
        while True:
            gstin = make_gstin(state, random_pan(rng, "C" if is_company else "F", name[0]))
            if gstin not in used_gstins:
                used_gstins.add(gstin)
                break
        profiles.append(
            VendorProfile(
                vendor=Vendor(vendor_id=f"V{i + 1:02d}", name=name, gstin=gstin, state_code=state),
                prefix=_prefix(name),
                style=rng.randrange(N_STYLES),
                next_serial=rng.randint(1, FIRST_SERIAL_MAX),
            )
        )
    return profiles
