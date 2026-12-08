import json
import os

from confluent_kafka import Producer

TOPIC = "walks.requested"

_producer = Producer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP_SERVERS"]})


def request_narration(walk_id: str) -> None:
    """One job per walk bought. The narrator reads this topic."""
    _producer.produce(TOPIC, key=walk_id, value=json.dumps({"walkId": walk_id}))
    _producer.flush()
