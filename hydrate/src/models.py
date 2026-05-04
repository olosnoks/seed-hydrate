from dataclasses import dataclass


@dataclass
class BusinessInput:
    business_id: int
    name: str
    type: str
    status: str
    create_date: str


@dataclass
class EnrichmentResult:
    business_id: int
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    city: str | None = None
    state: str | None = None
    zip: str | None = None
    website: str | None = None
    owner_name: str | None = None
    owner_phone: str | None = None
    owner_email: str | None = None
    raw_json: dict | None = None
