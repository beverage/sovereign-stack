import json
import os

from confluent_kafka import Producer

TOPIC = "appointments.booked"

_producer = Producer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"]})


def publish_booked(appointment: dict) -> None:
    """One event per booking. Whoever needs to act on a booking reads this topic."""
    _producer.produce(TOPIC, key=appointment["id"], value=json.dumps(appointment))
    _producer.flush()
