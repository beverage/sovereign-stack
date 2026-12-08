MATCH (n) WHERE NOT n:Package AND (NOT n:File OR EXISTS { (n)-[:USES|CALLS]->() })
OPTIONAL MATCH (n)-[r]->(m) WHERE NOT m:Package AND (NOT m:File OR EXISTS { (m)-[:USES|CALLS]->() })
RETURN n, r, m
