
import math
from dataclasses import dataclass

WEIGHT_RATE_RUB_PER_KG = 100
VOLUME_RATE_RUB_PER_M3 = 25000

MAX_WEIGHT_G = 4000 * 1000
MAX_VOLUME_DM3 = 16 * 1000


@dataclass
class DeliveryCalculation:
    total_weight_g: int
    total_volume_dm3: int
    goods_sum_rub: int
    delivery_cost_rub: int
    total_sum_rub: int
    billing_basis: str

    @property
    def total_weight_kg(self) -> float:
        return round(self.total_weight_g / 1000, 3)

    @property
    def total_volume_m3(self) -> float:
        return round(self.total_volume_dm3 / 1000, 4)


def calculate_delivery(items: list[dict]) -> DeliveryCalculation:

    total_weight_g = 0
    total_volume_dm3 = 0
    goods_sum_rub = 0

    for item in items:

        qty = int(item["qty"])
        weight = int(item["weight_g"])
        volume = int(item["volume_dm3"])
        price = int(item.get("price_rub", 0))

        if qty < 0:
            raise ValueError("Количество товара не может быть отрицательным.")

        if weight < 0 or volume < 0 or price < 0:
            raise ValueError("Вес, объём и цена не могут быть отрицательными.")

        if qty == 0:
            continue

        total_weight_g += qty * weight
        total_volume_dm3 += qty * volume
        goods_sum_rub += qty * price

    weight_kg = total_weight_g / 1000
    volume_m3 = total_volume_dm3 / 1000

    cost_by_weight = math.ceil(
        weight_kg * WEIGHT_RATE_RUB_PER_KG
    )

    cost_by_volume = math.ceil(
        volume_m3 * VOLUME_RATE_RUB_PER_M3
    )

    if cost_by_weight >= cost_by_volume:
        delivery_cost = cost_by_weight
        basis = "weight"
    else:
        delivery_cost = cost_by_volume
        basis = "volume"

    return DeliveryCalculation(
        total_weight_g=total_weight_g,
        total_volume_dm3=total_volume_dm3,
        goods_sum_rub=goods_sum_rub,
        delivery_cost_rub=delivery_cost,
        total_sum_rub=goods_sum_rub + delivery_cost,
        billing_basis=basis,
    )
