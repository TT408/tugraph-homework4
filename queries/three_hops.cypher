MATCH (s:Station)-[a:NEXT_TO]->(x:Station)-[b:NEXT_TO]->(y:Station)-[c:NEXT_TO]->(t:Station)
WHERE s.id=$source AND s.active='true' AND x.active='true' AND y.active='true' AND t.active='true'
RETURN DISTINCT x.id AS first_stop,y.id AS second_stop,t.id AS destination,
a.evidence AS evidence,b.evidence AS middle_evidence,c.evidence AS last_evidence LIMIT 100
