"""What the synthetic suppliers sell. HSN/SAC codes must exist in config/hsn_rates.csv."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CatalogItem:
    hsn_sac: str
    descriptions: tuple[str, ...]
    unit: str
    price_range: tuple[int, int]  # usual unit price in rupees
    qty_range: tuple[int, int]  # usual quantity per order


CATALOG: dict[str, CatalogItem] = {
    item.hsn_sac: item
    for item in [
        CatalogItem(
            "8471",
            ("Laptop computer", "Desktop computer", "Notebook PC"),
            "Nos",
            (35000, 90000),
            (1, 10),
        ),
        CatalogItem(
            "8443", ("Laser printer", "Multifunction printer"), "Nos", (12000, 40000), (1, 5)
        ),
        CatalogItem(
            "8504",
            ("UPS 1 kVA", "Online UPS 3 kVA", "SMPS power supply"),
            "Nos",
            (4000, 25000),
            (1, 10),
        ),
        CatalogItem(
            "8415",
            ("Split air conditioner 1.5 ton", "Window AC 1 ton"),
            "Nos",
            (30000, 55000),
            (1, 6),
        ),
        CatalogItem(
            "9403",
            ("Office chair", "Office desk", "Steel storage cabinet"),
            "Nos",
            (3000, 15000),
            (2, 40),
        ),
        CatalogItem(
            "3923",
            ("Plastic storage container", "PET jar 5 L", "Plastic crate"),
            "Nos",
            (80, 400),
            (20, 500),
        ),
        CatalogItem(
            "7318",
            ("Steel bolts M8 (box of 100)", "Hex screws M6 (box of 200)"),
            "Box",
            (300, 900),
            (5, 100),
        ),
        CatalogItem(
            "2523", ("Cement bag 50 kg", "OPC 53 grade cement 50 kg"), "Bag", (330, 450), (20, 400)
        ),
        CatalogItem("0902", ("Tea 1 kg pack", "Green tea 500 g pack"), "Kg", (300, 700), (5, 50)),
        CatalogItem(
            "998314",
            ("Software development services", "Web application development"),
            "Hrs",
            (1200, 3500),
            (10, 200),
        ),
        CatalogItem(
            "998311",
            ("Management consulting services", "Process advisory services"),
            "Job",
            (25000, 200000),
            (1, 1),
        ),
        CatalogItem(
            "997212", ("Office space rent", "Warehouse rent"), "Month", (40000, 250000), (1, 1)
        ),
        CatalogItem(
            "998713",
            ("Computer AMC services", "Network maintenance services"),
            "Job",
            (5000, 40000),
            (1, 1),
        ),
    ]
}

CATEGORIES: dict[str, tuple[str, ...]] = {
    "it_hardware": ("8471", "8443", "8504", "998713"),
    "office": ("9403", "3923", "0902", "8415"),
    "construction": ("2523", "7318", "3923"),
    "services": ("998314", "998311", "997212"),
}

CATEGORY_NAME_SUFFIXES: dict[str, tuple[str, ...]] = {
    "it_hardware": ("Infotech", "Computers", "Systems", "Technologies"),
    "office": ("Traders", "Office Supplies", "Enterprises", "Agencies"),
    "construction": ("Building Materials", "Hardware Stores", "Industries", "Suppliers"),
    "services": ("Consulting", "Solutions", "Services", "Associates"),
}

# A few cities per state for addresses (state code → cities).
CITIES: dict[str, tuple[str, ...]] = {
    "33": ("Chennai", "Coimbatore", "Madurai"),
    "29": ("Bengaluru", "Mysuru", "Hubballi"),
    "27": ("Mumbai", "Pune", "Nagpur"),
    "07": ("New Delhi",),
    "36": ("Hyderabad", "Warangal"),
    "32": ("Kochi", "Thiruvananthapuram"),
    "24": ("Ahmedabad", "Surat", "Vadodara"),
    "09": ("Noida", "Lucknow", "Kanpur"),
    "19": ("Kolkata", "Howrah"),
    "06": ("Gurugram", "Faridabad"),
    "21": ("Bhubaneswar",),
    "08": ("Jaipur",),
}
