"""Synthetic buyer branches and suppliers. All names and GSTINs are made up."""

import random
from decimal import Decimal

from faker import Faker

from invoiceguard.domain import Party, Supplier, money
from invoiceguard.generator.catalog import CATALOG, CATEGORIES, CATEGORY_NAME_SUFFIXES, CITIES
from invoiceguard.rules.gstin import make_gstin, random_pan

BUYER_NAME = "Demo Buyer Industries Pvt Ltd"
BUYER_BRANCHES = (("33", "Chennai"), ("29", "Bengaluru"))
HQ_SHARE = 0.7  # share of purchases billed to the first branch
NUMBER_STYLES = 4
STREETS = (
    "Main Road",
    "Industrial Estate",
    "Ring Road",
    "Station Road",
    "MG Road",
    "Nehru Street",
    "Gandhi Nagar",
    "Market Road",
    "Phase II",
    "SIDCO Estate",
)


def make_address(rng: random.Random, state_code: str) -> str:
    city = rng.choice(CITIES.get(state_code, ("City",)))
    pin = rng.randint(100000, 999999)
    return f"No. {rng.randint(1, 250)}, {rng.choice(STREETS)}, {city} - {pin}"


def make_buyer_branches(rng: random.Random) -> list[Party]:
    """One buyer company (one PAN) registered in two states."""
    pan = random_pan(rng, "C", BUYER_NAME[0])
    return [
        Party(
            name=BUYER_NAME,
            gstin=make_gstin(state, pan),
            state_code=state,
            address=make_address(rng, state).replace(rng.choice(CITIES[state]), city, 1),
        )
        for state, city in BUYER_BRANCHES
    ]


def pick_buyer(rng: random.Random, branches: list[Party]) -> Party:
    return branches[0] if rng.random() < HQ_SHARE else rng.choice(branches[1:])


def _prefix(name: str) -> str:
    initials = "".join(word[0] for word in name.split() if word[0].isalpha()).upper()
    return (initials + "XX")[:3]


def make_suppliers(rng: random.Random, fake: Faker, n: int, states: list[str]) -> list[Supplier]:
    suppliers: list[Supplier] = []
    used_names: set[str] = set()
    for i in range(n):
        category = rng.choice(sorted(CATEGORIES))
        while True:
            name = f"{fake.last_name()} {rng.choice(CATEGORY_NAME_SUFFIXES[category])}"
            is_company = rng.random() < 0.5
            if is_company:
                name += " Pvt Ltd"
            if name not in used_names:
                used_names.add(name)
                break
        state = rng.choice(states)
        holder_type = "C" if is_company else rng.choice("FP")
        options = CATEGORIES[category]
        items = rng.sample(options, k=rng.randint(min(2, len(options)), len(options)))
        suppliers.append(
            Supplier(
                id=f"S{i + 1:02d}",
                party=Party(
                    name=name,
                    gstin=make_gstin(state, random_pan(rng, holder_type, name[0])),
                    state_code=state,
                    address=make_address(rng, state),
                ),
                category=category,
                items=items,
                base_prices={
                    code: money(Decimal(rng.uniform(*CATALOG[code].price_range))) for code in items
                },
                invoice_prefix=_prefix(name),
                number_style=rng.randrange(NUMBER_STYLES),
                layout_id="",  # assigned once the test suppliers are chosen
            )
        )
    return suppliers
