from typing import Literal
from pydantic import BaseModel, Field, field_validator

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]
CITIES = {"Bengaluru": (12.9716,77.5946), "Mumbai": (19.076,72.8777),
          "Delhi": (28.6139,77.209), "Hyderabad": (17.385,78.4867),
          "Chennai": (13.0827,80.2707), "Pune": (18.5204,73.8567)}
ALIASES = {"peanuts":"peanut","groundnut":"peanut","groundnuts":"peanut","nuts":"tree_nut",
           "tree nuts":"tree_nut","tree_nuts":"tree_nut","milk":"dairy","lactose":"dairy",
           "eggs":"egg","wheat":"gluten","soya":"soy","prawn":"shellfish","prawns":"shellfish",
           "shrimp":"shellfish","crab":"shellfish"}
ALLERGENS = {"peanut","tree_nut","dairy","egg","gluten","soy","shellfish"}

def allergen(value: str) -> str:
    word = value.strip().lower().replace("-", "_")
    return ALIASES.get(word,word)

class Profile(BaseModel):
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str = "Bengaluru"
    budget: int = Field(default=500, ge=1, le=100000)
    address: str = Field(default="", max_length=400)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def city_valid(cls, value):
        val = next((c for c in CITIES if c.lower()==value.strip().lower()), None)
        if not val: raise ValueError("Choose one of: " + ", ".join(CITIES))
        return val

    @field_validator("allergens")
    @classmethod
    def allergens_valid(cls, values):
        normalized = sorted(set(map(allergen, values)))
        if set(normalized)-ALLERGENS:
            raise ValueError("Unsupported allergens cannot be verified by this dataset")
        return normalized

class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg","egg","nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    delivery_eta: int
    restaurant_name: str
    cuisine: str

class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    delivery_eta: int
    min_price: int
    dishes: list[Dish]

class SearchResult(BaseModel):
    restaurants: list[Restaurant]
    count: int

class Menu(BaseModel):
    restaurant_id: str
    restaurant_name: str
    is_open: bool
    dishes: list[Dish]

class CartItem(BaseModel):
    dish: Dish
    quantity: int
    line_total: int

class Cart(BaseModel):
    items: list[CartItem] = Field(default_factory=list)
    total: int = 0
    budget: int
    delivery_eta: int = 0
    requires_extra_confirmation: bool = False

class Preview(BaseModel):
    confirmation_id: str
    expires_at: str
    cart: Cart
    requires_extra_confirmation: bool
    message: str

class Order(BaseModel):
    order_id: str
    status: str
    created_at: str
    items: list[CartItem]
    total: int
    delivery_eta: int
    timeline: list[str]
