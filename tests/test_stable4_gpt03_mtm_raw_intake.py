import json,tempfile,unittest,hashlib
from pathlib import Path
from scripts.research.stable4_gpt03_mtm_raw_intake import parse,exact_id,audit,EXPECTED
class RawIntake(unittest.TestCase):
    def test_large_ids_and_ambiguous_json_rejected(self):
        d=parse(b'{"id":9007199254740993}')
        self.assertEqual(exact_id(d["id"]),"9007199254740993")
        for b in (b'{"id":1.0}',b'{"id":1e4}',b'{"id":true}'):
            with self.assertRaises(ValueError):exact_id(parse(b)["id"])
        with self.assertRaises(ValueError):parse(b'{"id":1,"id":2}')
    def test_exact_prior_capture_counts_and_byte_binding(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);windows=[{"windowId":str(i),"startTime":0,"endTimeExclusive":100} for i in range(11)]
            m={"schema":"gpt03-private-aster-raw-capture/v1","sourceClass":"AUTHORIZED_SIGNED_GET_RAW_RESPONSE_EXPORT","orderAuthority":False,"windows":windows,"responses":[]}
            def add(kind,idx,wid,rows):
                p=root/f'{kind}-{idx}.json';b=json.dumps(rows).encode();p.write_bytes(b)
                m["responses"].append({"kind":kind,"windowId":str(wid),"accountScope":"private","symbol":"BTCUSDT","path":p.name,"sha256":hashlib.sha256(b).hexdigest(),"httpStatus":200,"method":"GET","rowCount":len(rows)})
            for i in range(57):
                n=193 if i==0 else 0
                add("userTrades",i,i%11,[{"id":9007199254740993+j,"orderId":j,"symbol":"BTCUSDT","time":1} for j in range(n)])
            inc=[{"tranId":9007199254740993+j,"incomeType":k,"time":1} for k,n in EXPECTED.items() for j in range(n)]
            for i in range(11):add("income",i,i,inc if i==0 else [])
            r=audit(m,root);self.assertEqual(r["rows"],{"userTrades":193,"income":560})
            self.assertFalse(r["ownerCertified"]);self.assertFalse(r["mtmCertified"])
            self.assertNotIn("9007199254740993",json.dumps(r));self.assertNotIn('"private"',json.dumps(r))
            (root/"income-0.json").write_bytes(b"[]")
            with self.assertRaises(ValueError):audit(m,root)
