import json
import os

from confluent_kafka import Consumer

from .mailer import send_confirmation
from .sms import send_reminder

TOPIC = "appointments.booked"


def run() -> None:
    consumer = Consumer({
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        "group.id": "praxanto-reminders",
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([TOPIC])
    while True:
        message = consumer.poll(1.0)
        if message is None or message.error():
            continue
        appointment = json.loads(message.value())
        send_confirmation(appointment)
        send_reminder(appointment)


if __name__ == "__main__":
    run()
