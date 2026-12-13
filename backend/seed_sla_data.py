
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.warehouse import Warehouse
from app.models.order import Order
from app.models.delivery import Delivery


now = datetime.now(timezone.utc)

with SessionLocal() as db:

    # Create a warehouse
    warehouse = Warehouse(
        id=uuid4(),
        warehouse_code="WH-TEST-01",
        name="Test Warehouse",
        city="Hyderabad",
    )

    db.add(warehouse)
    db.flush()

    # Three test orders with different deadlines
    test_orders = [
        {
            "number": "SLA-TEST-001",
            "deadline": now + timedelta(hours=5),
        },
        {
            "number": "SLA-TEST-002",
            "deadline": now + timedelta(minutes=30),
        },
        {
            "number": "SLA-TEST-003",
            "deadline": now - timedelta(hours=2),
        },
    ]

    for item in test_orders:
        order = Order(
            id=uuid4(),
            order_number=item["number"],
            customer_reference=None,
            warehouse_id=warehouse.id,
            order_status="PENDING",
            created_at=now,
            promised_delivery_at=item["deadline"],
            updated_at=now,
        )

        db.add(order)
        db.flush()

        delivery = Delivery(
            id=uuid4(),
            order_id=order.id,
            delivery_partner_id=None,
            delivery_status="IN_TRANSIT",
            assigned_at=None,
            dispatched_at=None,
            delivered_at=None,
            created_at=now,
        )

        db.add(delivery)

    db.commit()

    print("Successfully inserted 3 SLA test orders.")

    for item in test_orders:
        print(item["number"])
