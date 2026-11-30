from datetime import datetime
from urllib.parse import quote, urlencode

from pydantic import AwareDatetime, BaseModel, Field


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


class OfferPrice(BaseModel):
    totalPrice: Price


class Mapping(BaseModel):
    pageSlug: str | None = None
    pageType: str | None = None


class CatalogNamespace(BaseModel):
    mappings: list[Mapping] | None = None


class Category(BaseModel):
    path: str


class Offer(BaseModel):
    id: str = Field(min_length=1)
    namespace: str = Field(min_length=1)
    title: str = Field(min_length=1)
    promotions: Promotions | None
    price: OfferPrice
    catalogNs: CatalogNamespace | None = None
    offerMappings: list[Mapping] | None = None
    productSlug: str | None = None
    urlSlug: str | None = None
    categories: list[Category] = []

    def store_url(self) -> str:
        mappings = (self.offerMappings or []) + (
            self.catalogNs.mappings or [] if self.catalogNs else []
        )
        slug = next((m.pageSlug for m in mappings if m.pageSlug), None)
        slug = slug or self.productSlug or self.urlSlug
        if not slug:
            return f"https://store.epicgames.com/en-US/browse?{urlencode({'q': self.title})}"
        slug = slug.removesuffix("/home").strip("/")
        section = (
            "bundles" if any(c.path == "bundles" for c in self.categories) else "p"
        )
        return f"https://store.epicgames.com/en-US/{section}/{quote(slug, safe='/')}"


class SearchStore(BaseModel):
    elements: list[Offer]


class Catalog(BaseModel):
    searchStore: SearchStore


class Data(BaseModel):
    Catalog: Catalog


class Response(BaseModel):
    data: Data


class EpicGamesClient:
    url = (
        "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
        "?locale=en-US&country=US&allowCountries=US"
    )

    @staticmethod
    def parse(response: bytes) -> list[Offer]:
        return Response.model_validate_json(response).data.Catalog.searchStore.elements

    @staticmethod
    def current_promotions(offer: Offer, now: datetime) -> list[Promotion]:
        if offer.promotions is None:
            return []
        if (
            offer.price.totalPrice.originalPrice <= 0
            or offer.price.totalPrice.discountPrice != 0
        ):
            return []
        return [
            promotion
            for group in offer.promotions.promotionalOffers
            for promotion in group.promotionalOffers
            if promotion.discountSetting.discountType == "PERCENTAGE"
            and promotion.discountSetting.discountPercentage == 0
            and promotion.startDate <= now < promotion.endDate
        ]
