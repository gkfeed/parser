from datetime import datetime
from urllib.parse import quote, urlencode

from pydantic import AliasPath, AwareDatetime, BaseModel, Field


class Discount(BaseModel):
    discountType: str
    discountPercentage: int


class Promotion(BaseModel):
    startDate: AwareDatetime
    endDate: AwareDatetime
    discountSetting: Discount


class PromotionGroup(BaseModel):
    promotionalOffers: list[Promotion]


class Promotions(BaseModel):
    promotionalOffers: list[PromotionGroup]


class Price(BaseModel):
    originalPrice: int
    discountPrice: int


class Mapping(BaseModel):
    pageSlug: str | None = None


class CatalogNamespace(BaseModel):
    mappings: list[Mapping] | None = None


class Category(BaseModel):
    path: str


class Offer(BaseModel):
    id: str = Field(min_length=1)
    namespace: str = Field(min_length=1)
    title: str = Field(min_length=1)
    promotions: Promotions | None
    price: Price = Field(validation_alias=AliasPath("price", "totalPrice"))
    catalogNs: CatalogNamespace | None = None
    offerMappings: list[Mapping] | None = None
    productSlug: str | None = None
    urlSlug: str | None = None
    categories: list[Category] = Field(default_factory=list)

    def current_promotions(self, now: datetime) -> list[Promotion]:
        if self.promotions is None:
            return []
        if self.price.originalPrice <= 0 or self.price.discountPrice != 0:
            return []
        return [
            promotion
            for group in self.promotions.promotionalOffers
            for promotion in group.promotionalOffers
            if promotion.discountSetting.discountType == "PERCENTAGE"
            and promotion.discountSetting.discountPercentage == 0
            and promotion.startDate <= now < promotion.endDate
        ]

    def store_url(self) -> str:
        catalog_mappings = self.catalogNs.mappings if self.catalogNs else None
        mappings = (self.offerMappings or []) + (catalog_mappings or [])
        slug = next((m.pageSlug for m in mappings if m.pageSlug), None)
        slug = slug or self.productSlug or self.urlSlug
        if not slug:
            return f"https://store.epicgames.com/en-US/browse?{urlencode({'q': self.title})}"
        slug = slug.removesuffix("/home").strip("/")
        section = (
            "bundles" if any(c.path == "bundles" for c in self.categories) else "p"
        )
        return f"https://store.epicgames.com/en-US/{section}/{quote(slug, safe='/')}"


class PromotionsResponse(BaseModel):
    offers: list[Offer] = Field(
        validation_alias=AliasPath("data", "Catalog", "searchStore", "elements")
    )
    errors: list[dict[str, object]] = Field(default_factory=list)


class EpicGamesClient:
    url = (
        "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
        "?locale=en-US&country=US&allowCountries=US"
    )

    @staticmethod
    def parse(response: bytes) -> list[Offer]:
        promotions = PromotionsResponse.model_validate_json(response)
        if promotions.errors:
            raise ValueError("Epic Games promotions response contains GraphQL errors")
        return promotions.offers
