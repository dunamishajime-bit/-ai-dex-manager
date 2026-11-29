"""Offline source-method fixture. No runtime constructor or venue client."""
import ast
import dataclasses
import hashlib
import json
import unittest
import types
from pathlib import Path
from typing import List,Tuple
from datetime import datetime

ROOT=Path(__file__).resolve().parents[1]
PINS={'scripts/disdex_v52_aster_only_legacy_engine.py': '62d108844c999e4bd3579da1cac550a25bb55557727041092e21c8546b3693e5', 'scripts/disdex_v11eq_aster_only_live_engine.py': 'b72cf362c2d4c043df75076030daeb9391928716a2d4a5abfb0b851224a6fb1f', 'scripts/disdex_v13d_v11eq_stock_live_engine.py': 'e1c6f16b5deb514fa636c44a859294fec8ee8f81e0dac3ef405cd55a3056a9d8', 'config/v52V50Runtime.json': 'e6f15b394f33b1e37329f5998844e8839059425e16cc3d25d4a227dc4cec559b'}
def read(path):
    b=(ROOT/path).read_bytes()
    if hashlib.sha256(b).hexdigest()!=PINS[path]: raise AssertionError("SOURCE_CHANGED:"+path)
    return b.decode("utf-8-sig")
v52=ast.parse(read("scripts/disdex_v52_aster_only_legacy_engine.py"))
legacy=ast.parse(read("scripts/disdex_v11eq_aster_only_live_engine.py"))
base_tree=ast.parse(read("scripts/disdex_v13d_v11eq_stock_live_engine.py"))
config=json.loads(read("config/v52V50Runtime.json"))
def cls(tree,name): return next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==name)
def method(tree,c,m): return next(n for n in cls(tree,c).body if isinstance(n,ast.FunctionDef) and n.name==m)
def compile_nodes(nodes,ns):
    future=ast.ImportFrom(module="__future__",names=[ast.alias(name="annotations")],level=0)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[future,*nodes],type_ignores=[])),"<offline-source-methods>","exec"),ns)
NOW=1790000000000
class V52Fixtures(unittest.TestCase):
    def setUp(self):
        self.ns={"__name__":__name__,"dataclasses":dataclasses,"List":List,"Tuple":Tuple}
        # Only extract literal constants, dataclasses and specifically selected methods.
        constants=[n for n in base_tree.body if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and (n.targets[0].id.startswith("V11_") or n.targets[0].id=="SYMBOLS")]
        compile_nodes(constants+[cls(base_tree,"Book"),cls(base_tree,"ReferenceQuote"),method(base_tree,"StockEngine","estimate_v11_cost"),method(base_tree,"StockEngine","v11_candidates")],self.ns)
        b=types.SimpleNamespace(**{k:v for k,v in self.ns.items() if k.startswith("V11_") or k=="SYMBOLS"})
        b.now_ms=lambda:NOW
        b.finite=lambda x,d=0:float(x) if x is not None else d
        b.bps_change=lambda x,y:(x/y-1)*10000
        b.ny_seconds=lambda:12*3600
        b.clock=lambda s:sum(int(v)*60**i for i,v in enumerate(reversed(s.split(":"))))
        self.ns.update(base=b,now_ms=b.now_ms,finite=b.finite,bps_change=b.bps_change)
        self.ns.update(V11_SLOT="V11_EQ",V50_SLOT="V50_POST_OPEN_BASIS",V50_MIN_ENTRY_BASIS_BPS=config["minimumEntryBasisBps"],V50_MAX_ADVERSE_BASIS_MOVE_BPS=10.0,V50_MAX_ROUND_TRIP_COST_BPS=config["maximumRoundTripCostBps"],V50_CONVERGENCE_BPS=config["convergenceBps"],V50_MIN_NET_EDGE_BPS=config["minimumNetEdgeBps"],V50_MAX_SPREAD_BPS=config["maximumSpreadBps"],V50_BASIS_STOP_MULTIPLE=config["basisStopMultiple"],V50_MAX_HOLDING_HOURS=config["maximumHoldingHours"],append_v52_diagnostic=lambda *a,**kw:None)
        self.v11=self.ns["v11_candidates"]
        compile_nodes([method(v52,"V52AsterOnlyEngine","v50_candidate"),method(v52,"V52AsterOnlyEngine","manage_positions")],self.ns)
        self.s=types.SimpleNamespace(state={"v50SignalBasis":{"11:30":{"NVDA":100}},"v11SignalBasis":{"NVDA":100},"v11SignalSelectedSymbol":"NVDA"},v11_notional=200,stock_gross_cap=4,aster_maker_fee_bps=0,aster_taker_fee_bps=6,v11_safety_buffer_bps=5,spreads={"NVDA":[(NOW-i*1000,4) for i in range(5)]},mids={"NVDA":[(NOW-1000,101)]})
        self.s.estimate_v11_cost=types.MethodType(self.ns["estimate_v11_cost"],self.s)
        self.pos={}
        self.closed=[]
        self.s.positions=lambda:self.pos
        self.s.current_local_time=lambda:datetime(2026,9,21,11,30)
        self.s.gross_snapshot=lambda:{"equityUsd":100,"stockGross":0,"totalGross":0}
        self.s._amzn_short_yahoo_gate=lambda _:{"status":"BLOCKED","reason":"AMZN_REFERENCE_MISSING"}
        self.s.save=lambda:None
        self.s.log=lambda *a,**kw:None
        self.s.close_slot=lambda slot,reason:self.closed.append((slot,reason))
    def row(self,sym="NVDA",mid=101,age=0,depth=100):
        Book=self.ns["Book"];Quote=self.ns["ReferenceQuote"]
        bid,ask=mid-.02,mid+.02
        a=Book("SYNTHETIC_ONLY",sym,bid,depth,ask,depth,[(bid,depth)],[(ask,depth)],NOW-age,NOW-age)
        return (a,a,Quote(sym,100,NOW-age,NOW-age,"SYNTHETIC_ONLY"))
    def test_actual_v50_native_model_candidate(self):
        c,rej=self.ns["v50_candidate"](self.s,"11:30",{"NVDA":self.row()},200)
        self.assertEqual(rej["NVDA"],[])
        self.assertEqual(c["symbol"],"NVDA");self.assertEqual(c["side"],"SELL")
    def test_actual_v50_stale_depth_basis_refused(self):
        for row,reason in [(self.row(age=2000),"STALE_DATA"),(self.row(depth=.01),"DEPTH_BELOW_2X"),(self.row(mid=100.1),"BASIS_BELOW_60")]:
            c,rej=self.ns["v50_candidate"](self.s,"11:30",{"NVDA":row},200)
            self.assertIsNone(c);self.assertIn(reason,rej["NVDA"])
    def test_actual_v11_selector_uses_full_universe_and_spread_history(self):
        rows={sym:self.row(sym,101 if sym=="NVDA" else 100.1) for sym in self.ns["SYMBOLS"]}
        c,rej=self.v11(self.s,rows)
        self.assertEqual(rej["NVDA"],[]);self.assertEqual(c["symbol"],"NVDA")
        self.s.spreads["NVDA"]=[]
        c,rej=self.v11(self.s,rows)
        self.assertIsNone(c);self.assertIn("SPREAD_HISTORY_INSUFFICIENT",rej["NVDA"])
    def test_actual_v50_exit_intents_only(self):
        for mid,expected in [(100.1,"BASIS_CONVERGED"),(102,"BASIS_STOP"),(101,"TIME_3H")]:
            self.closed.clear()
            self.pos={"V50_POST_OPEN_BASIS":{"symbol":"NVDA","entryBasisBps":100,"nextCheckpointAt":NOW,"checksCompleted":2,"maximumExitAt":NOW+3600000}}
            self.ns["manage_positions"](self.s,{"NVDA":self.row(mid=mid)})
            self.assertEqual(self.closed,[("V50_POST_OPEN_BASIS",expected)])
    def test_actual_v50_missing_checkpoint_exit(self):
        self.pos={"V50_POST_OPEN_BASIS":{"symbol":"NVDA","entryBasisBps":100,"nextCheckpointAt":NOW-301000}}
        self.ns["manage_positions"](self.s,{"NVDA":self.row()})
        self.assertEqual(self.closed,[("V50_POST_OPEN_BASIS","MISSED_CHECKPOINT_FAIL_CLOSED")])
    def test_current_route_not_old_hedge(self):
        n=method(legacy,"AsterOnlyStockEngine","books_and_refs")
        src=ast.unparse(n)
        self.assertIn("self.aster.book",src);self.assertIn("self.reference.quote",src);self.assertNotIn("self.xyz.book",src)
        self.assertEqual(config["windowsNy"],["11:30","12:30","13:30"])
        self.assertEqual((config["stockAggregateGross"],config["slotGross"]),(4,2))
