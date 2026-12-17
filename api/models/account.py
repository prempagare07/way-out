"""Request bodies for the account routes: a household's own details, consent, a driver application."""

import re
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from api.models.household import Mobility

# The consent wording shown on /me is fixed; this names the version a person agreed to.
CONSENT_TEXT_VERSION = "2026-12-v1"
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _us_phone(v: str) -> str:
    """Same rule as the old volunteer route: +1 and 10 digits."""
    if not v.startswith("+1") or len(v) != 12 or not v[1:].isdigit():
        raise ValueError("phone must be a US number (+1 and 10 digits)")
    return v


def _email(v: str) -> str:
    v = v.strip()
    if len(v) > 254 or not EMAIL.match(v):
        raise ValueError("not an email address")
    return v


UsPhone = Annotated[str, AfterValidator(_us_phone)]
Email = Annotated[str, AfterValidator(_email)]
Address = Annotated[str, Field(min_length=3, max_length=160)]
Lon = Annotated[float, Field(ge=-180, le=180)]
Lat = Annotated[float, Field(ge=-90, le=90)]


class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    calls: bool
    texts: bool


class HouseholdIn(BaseModel):
    """PUT /me/household (the resident) and, with `name`, POST /households (an operator, by phone)."""

    model_config = ConfigDict(extra="forbid")

    address: Address
    lon: Lon
    lat: Lat
    people: int = Field(ge=1, le=30)
    mobility: list[Mobility] = Field(default_factory=list, max_length=30)
    phone: UsPhone
    consent: Consent
    # Left out: a new household starts in English; an existing one keeps what it has (a call may have set es).
    language: Literal["en", "es"] | None = None


class MyHouseholdIn(HouseholdIn):
    """PUT /me/household: `phone` may be left out once the household exists (the stored number is kept), so
    turning calls off never needs the number typed again. The first save needs it."""

    phone: UsPhone | None = None


class OperatorHouseholdIn(HouseholdIn):
    name: str = Field(min_length=1, max_length=80)


class DriverApplicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=60)
    phone: UsPhone
    seats: int = Field(ge=1, le=8)
    wheelchair: bool
    address: Address
    lon: Lon
    lat: Lat
    consent: Consent


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    role: Literal["operator", "admin"]


class OpsControlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    realCalls: bool | None = None
    fireZones: bool | None = None
