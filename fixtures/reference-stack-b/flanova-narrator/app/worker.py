import json
import os

from confluent_kafka import Consumer

from .places import places_on
from .script import narration_for
from .storage import store_audio
from .voice import speak

TOPIC = "walks.requested"


def run() -> None:
    consumer = Consumer({
        "bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"],
        "group.id": "flanova-narrator",
        "auto.offset.reset": "earliest",
    })
    consumer.subscribe([TOPIC])
    while True:
        message = consumer.poll(1.0)
        if message is None or message.error():
            continue
        walk_id = json.loads(message.value())["walkId"]
        text = narration_for(places_on(walk_id))
        store_audio(walk_id, speak(text))


if __name__ == "__main__":
    run()
