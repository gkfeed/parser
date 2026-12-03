from typing import Self

from pydantic import AwareDatetime, BaseModel, Field, model_validator


class SteamPrice(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    initial: int = Field(ge=0, strict=True)
    final: int = Field(ge=0, strict=True)
    discount_percent: int = Field(ge=0, le=100, strict=True)
    initial_formatted: str
    final_formatted: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_amounts(self) -> Self:
        if (
            self.final > self.initial
            or self.discount_percent
            and self.final == self.initial
        ):
            raise ValueError("Inconsistent Steam price")
        return self


class SteamOffer(BaseModel):
    price: SteamPrice
    name: str | None = None


class SteamWishlistObservation(BaseModel):
    country: str = Field(pattern=r"^[A-Z]{2}$")
    observed_at: AwareDatetime
    offers: dict[int, SteamOffer | None]
