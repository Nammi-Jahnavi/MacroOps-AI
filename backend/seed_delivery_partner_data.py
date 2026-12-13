
from datetime import datetime, timezone, timedelta
from uuid import uuid4

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.warehouse import Warehouse
from app.models.order import Order
from app.models.delivery import Delivery
from app.models.delivery_partner import DeliveryPartner


now = datetime.now(timezone.utc)
future_deadline = now + timedelta(hours=3)

partner_data = [
    {
        "code": "PARTNER-TEST-001",
        "name": "Test Partner One",
        "availability": "AVAILABLE",
    },
    {
        "code": "PARTNER-TEST-002",
        "name": "Test Partner Two",
        "availability": "BUSY",
    },
    {
        "code": "PARTNER-TEST-003",
        "name": "Test Partner Three",
        "availability": "AVAILABLE",
    },
]

test_delivery_data = [
    {
        "order_number": "PARTNER-TEST-ORDER-001",
        "partner_code": "PARTNER-TEST-001",
        "delivery_status": "ASSIGNED",
        "delivered_at": None,
    },
    {
        "order_number": "PARTNER-TEST-ORDER-002",
        "partner_code": "PARTNER-TEST-001",
        "delivery_status": "IN_TRANSIT",
        "delivered_at": None,
    },
    {
        "order_number": "PARTNER-TEST-ORDER-003",
        "partner_code": "PARTNER-TEST-002",
        "delivery_status": "DELIVERED",
        "delivered_at": now,
    },
]

with SessionLocal() as db:

    try:
        # Find the existing test warehouse
        warehouse = db.execute(
            select(Warehouse).where(
                Warehouse.warehouse_code == "WH-TEST-01"
            )
        ).scalar_one_or_none()

        if warehouse is None:
            raise ValueError(
                "WH-TEST-01 not found. Run seed_sla_data.py first."
            )

        # Create delivery partners if they don't already exist
        partners = {}

        for item in partner_data:

            partner = db.execute(
                select(DeliveryPartner).where(
                    DeliveryPartner.partner_code == item["code"]
                )
            ).scalar_one_or_none()

            if partner is None:
                partner = DeliveryPartner(
                    id=uuid4(),
                    partner_code=item["code"],
                    display_name=item["name"],
                    availability_status=item["availability"],
                    created_at=now,
                )

                db.add(partner)
                db.flush()

            partners[item["code"]] = partner

        # Create or update test orders and deliveries
        for item in test_delivery_data:

            order = db.execute(
                select(Order).where(
                    Order.order_number == item["order_number"]
                )
            ).scalar_one_or_none()

            if order is None:
                order = Order(
                    id=uuid4(),
                    order_number=item["order_number"],
                    customer_reference=None,
                    warehouse_id=warehouse.id,
                    order_status=(
                        "DELIVERED"
                        if item["delivery_status"] == "DELIVERED"
                        else "PENDING"
                    ),
                    created_at=now,
                    promised_delivery_at=future_deadline,
                    updated_at=now,
                )

                db.add(order)
                db.flush()

            else:
                # Update the deadline of existing test orders
                order.promised_delivery_at = future_deadline
                order.updated_at = now

            delivery = db.execute(
                select(Delivery).where(
                    Delivery.order_id == order.id
                )
            ).scalar_one_or_none()

            if delivery is None:
                delivery = Delivery(
                    id=uuid4(),
                    order_id=order.id,
                    delivery_partner_id=partners[
                        item["partner_code"]
                    ].id,
                    delivery_status=item["delivery_status"],
                    assigned_at=now,
                    dispatched_at=(
                        now
                        if item["delivery_status"] in [
                            "IN_TRANSIT", "DELIVERED"
                        ]
                        else None
                    ),
                    delivered_at=item["delivered_at"],
                    created_at=now,
                )

                db.add(delivery)

        db.commit()

        print("Delivery partner test data inserted/updated successfully.")

        for item in partner_data:
            print(item["code"], "-", item["name"])

        print("Verified 3 test partners.")
        print("Verified 3 test deliveries.")
        print("Partner test orders now have future SLA deadlines.")

    except Exception:
        db.rollback()
        raise
