"""Independent checks of supplemental GPT01 offline evidence; no order authority."""
import gzip,json,math,unittest,collections
from pathlib import Path
P=Path(__file__).resolve().parents[1]/"docs/research/stable4-dd30-gpt01"
def read(p):
    b=p.read_bytes()
    return json.loads(gzip.decompress(b) if p.suffix==".gz" else b)
class SupplementalEvidence(unittest.TestCase):
    def test_p91_strict_gross(self):
        a=read(P/"p91/T04-candidates-and-exits.json.gz")
        b=read(P/"p91-strict/T04-candidates-and-exits.json.gz")
        self.assertEqual(a["decisions"],b["decisions"])
        s=read(P/"p91-strict/T04-summary.json")
        self.assertEqual(s["grossMode"],"STRICT_FIXED_1X")
        self.assertFalse(s["fullNativeBt"])
        for r in s["results"]:
            d=read(P/"p91-strict"/f'T04-{r["bps"]}-{r["sizing"]}.json.gz')
            self.assertEqual(d["summary"],r)
            self.assertEqual((r["closed"],r["wins"]),(47,29))
            self.assertEqual(len(d["marks"]),105121)
            for x in d["ledger"]:
                self.assertAlmostEqual(x["entryFee"],x["notional"]*r["bps"]/20000,places=8)
                if r["sizing"]=="FIXED_INITIAL":self.assertAlmostEqual(x["notional"],10000.,places=8)
                self.assertAlmostEqual(x["netPnl"],sum(y["pnl"]-y["fee"] for y in d["partialEvents"] if y["id"]==x["id"])-x["entryFee"]+x["funding"],places=8)
    def test_q102_overdue_sensitivity(self):
        a=read(P/"q102/T05-d126-selected-exits.json")
        b=read(P/"q102-overdue-sensitivity/T05-d126-selected-exits.json")
        changed=[]
        for x,y in zip(a["rows"],b["rows"],strict=True):
            self.assertEqual(x["signal"],y["signal"])
            if x!=y:
                self.assertEqual(x["status"],"TIME_EXIT_PRICE_UNAVAILABLE")
                self.assertEqual(y["reason"],"TIME_OVERDUE_FIRST_POSITIVE_M5_CLOSE")
                self.assertEqual(x["entryPrice"],y["entryPrice"])
                changed.append((x["signal"]["symbol"],(y["exitTs"]-x["observedThrough"])//60000))
        self.assertEqual(sorted(changed),[("AVAXUSDT",10),("FETUSDT",10),("RENDERUSDT",5)])
        s=read(P/"q102-overdue-sensitivity/T05-summary.json")
        self.assertFalse(s["fullNativeBt"])
        for r in s["results"]:
            d=read(P/"q102-overdue-sensitivity"/f'T05-{r["bps"]}-{r["sizing"]}.json.gz')
            self.assertEqual(d["summary"],r)
            self.assertFalse(r["unresolved"])
            self.assertEqual(len(d["ledger"]),13)
            self.assertEqual(len(d["marks"]),105121)
            for x in d["ledger"]:
                self.assertAlmostEqual(x["netPnl"],x["side"]*x["quantity"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"]+x["funding"],places=8)
    def test_expanded_local_archive(self):
        r=read(P/"q102/T05-expanded-local-archive-readiness.json")
        self.assertEqual((r["readyClocks"],r["blockedClocks"]),(942,7818))
        self.assertFalse(r["fullAnnualReplay"])
        self.assertEqual(len(r["symbols"]),20)
        by={x["symbol"]:x for x in r["symbols"]}
        for s in ("FETUSDT","LDOUSDT"):
            self.assertEqual(by[s]["firstValidUtc"],"2026-01-09T18:00:00+00:00")
            self.assertEqual(by[s]["readyClocks"],942)
    def test_synthetic_evidence(self):
        paths=sorted((P/"p91-synthetic").glob("*/T04-summary.json"))
        self.assertEqual(len(paths),4)
        paths+=[P/"v4-synthetic/BEAR-202611272401/exit/T03-exit-summary.json"]
        for f in paths:
            d=read(f);prefix="T04" if "p91-synthetic" in str(f) else "T03"
            self.assertFalse(d["orderAuthority"]);self.assertFalse(d["venueFillCertified"])
            for r in d["results"]:
                a=read(f.parent/f'{prefix}-{r["bps"]}-{r["sizing"]}.json.gz')
                self.assertEqual(a["summary"],r)
                self.assertEqual(len(a["marks"]),105121)
                self.assertEqual(len(a["ledger"]),r["closed"])
                self.assertEqual(sum(x["netPnl"]>0 for x in a["ledger"]),r["wins"])
                self.assertFalse(a["fundEvents"])
                self.assertAlmostEqual(100*max(x["dd"] for x in a["marks"] if x["dd"] is not None),r["maxObservedDdPct"],places=7)
    def test_v4_strict_rank_hold(self):
        a=read(P/"v4-exit/T03-independent-model-exits.json.gz")
        b=read(P/"v4-strict-rank/T03-independent-model-exits.json.gz")
        self.assertEqual(a,b)
        s=read(P/"v4-strict-rank/T03-exit-summary.json")
        self.assertEqual(s["admissionMode"],"NATIVE_RANK_HOLD_SENSITIVITY")
        self.assertFalse(s["fullNativeBt"])
        for r in s["results"]:
            d=read(P/"v4-strict-rank"/f'T03-{r["bps"]}-{r["sizing"]}.json.gz')
            self.assertEqual(d["summary"],r)
            by=collections.defaultdict(list)
            for x in d["admission"]:by[x["ts"]].append(x)
            for v in by.values():
                hold=False
                for x in v:
                    if hold:self.assertEqual(x["reason"],"HIGHER_RANK_ADMISSION_HOLD")
                    elif x["reason"] not in ("MODEL_ENTER","LATE_FIRST_OBSERVATION"):hold=True
            self.assertEqual(len(d["ledger"]),r["closed"])
            for x in d["ledger"]:
                sg=1 if x["side"]=="LONG" else -1
                self.assertAlmostEqual(x["netPnl"],sg*x["qty"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"]+x["funding"],places=8)
    def test_q102_full_universe_bear_synthetic_wallet(self):
        q=P/"q102-synthetic-screened"
        audit=read(q/"T05-BEAR-checkpoint-audit.json")
        s=read(q/"BEAR-wallet/T05-wallet-summary.json")
        self.assertEqual((audit["months"],audit["clocks"],audit["nativeCacheParityChecks"]),(12,8760,16))
        self.assertEqual(s["clocks"],8760)
        self.assertEqual(s["candidateCount"],1055)
        self.assertTrue(s["completeAnnual"])
        self.assertFalse(s["fullNativeBt"])
        self.assertFalse(s["orderAuthority"])
        self.assertEqual(audit["checkpointSha256"],s["inputPins"])
        cursor=1759276800000;count=0
        for f in sorted((q/"T05-BEAR.json.BEAR.monthly").glob("*.json")):
            d=read(f)
            self.assertEqual(d["begin"],cursor)
            for x in d["records"]:
                self.assertEqual(x["decisionTs"],cursor)
                cursor+=3600000
                if x.get("signal"):
                    self.assertEqual(x["signal"]["dataCutoffTs"],x["decisionTs"]-3600000)
                    if x.get("exit",{}).get("entryPrice") is not None:
                        self.assertEqual(x["exit"]["modelEntryTs"],x["decisionTs"]+300000)
                        count+=1
            self.assertEqual(d["finish"],cursor)
        self.assertEqual((cursor,count),(1790812800000,1055))
        for r in s["results"]:
            d=read(q/"BEAR-wallet"/f'T05-{r["bps"]}-{r["sizing"]}.json.gz')
            self.assertEqual(d["summary"],r)
            self.assertEqual(len(d["marks"]),105121)
            self.assertEqual((r["closed"],r["wins"]),(15,11))
            self.assertTrue(r["ddLatched"])
            self.assertFalse(r["unknown"])
            self.assertEqual(len(d["admission"]),1055)
            self.assertTrue(all(x["exitTs"]<=y["entryTs"] for x,y in zip(d["ledger"],d["ledger"][1:])))
            for x in d["ledger"]:
                self.assertAlmostEqual(x["netPnl"],x["side"]*x["quantity"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"],places=8)
    def test_strict_synthetic_p91_checkpoints(self):
        cases=sorted((P/"p91-strict-synthetic").glob("*/T04-summary.json"))
        self.assertTrue(cases)
        for f in cases:
            regime=f.parent.name
            s=read(f)
            self.assertEqual(s["grossMode"],"STRICT_FIXED_1X")
            self.assertEqual(s["marketMode"],"SYNTHETIC")
            self.assertEqual(s["clocks"],8760)
            self.assertFalse(s["orderAuthority"]);self.assertFalse(s["venueFillCertified"])
            a=read(P/"p91-synthetic"/regime/"T04-candidates-and-exits.json.gz")
            b=read(f.parent/"T04-candidates-and-exits.json.gz")
            self.assertEqual(a["decisions"],b["decisions"])
            self.assertEqual(len(b["models"]),s["candidateCount"])
            for r in s["results"]:
                d=read(f.parent/f'T04-{r["bps"]}-{r["sizing"]}.json.gz')
                self.assertEqual(d["summary"],r)
                self.assertEqual(len(d["marks"]),105121)
                self.assertEqual(len(d["ledger"]),r["closed"])
                self.assertEqual(sum(x["netPnl"]>0 for x in d["ledger"]),r["wins"])
                self.assertFalse(d["fundEvents"])
                for x in d["ledger"]:
                    self.assertAlmostEqual(x["entryFee"],x["notional"]*r["bps"]/20000,places=7)
                    if r["sizing"]=="FIXED_INITIAL":self.assertAlmostEqual(x["notional"],10000.,places=7)
                    self.assertAlmostEqual(x["netPnl"],sum(y["pnl"]-y["fee"] for y in d["partialEvents"] if y["id"]==x["id"])-x["entryFee"]+x["funding"],places=7)
    def test_v4_all_sealed_synthetic_checkpoints(self):
        cases=sorted((P/"v4-synthetic").glob("*/exit/T03-exit-summary.json"))
        self.assertTrue(cases)
        for f in cases:
            s=read(f);self.assertFalse(s["orderAuthority"]);self.assertFalse(s["venueFillCertified"])
            models=read(f.parent/"T03-independent-model-exits.json.gz")["models"]
            self.assertEqual(len(models),s["candidates"])
            self.assertEqual(len(set(x["key"] for x in models)),len(models))
            for r in s["results"]:
                d=read(f.parent/f'T03-{r["bps"]}-{r["sizing"]}.json.gz')
                self.assertEqual(d["summary"],r)
                self.assertEqual(len(d["marks"]),105121)
                self.assertEqual(len(d["ledger"]),r["closed"])
                self.assertEqual(len(d["admission"]),len(models))
                self.assertFalse(d["fundEvents"])
                for x in d["ledger"]:
                    self.assertAlmostEqual(x["netPnl"],(1 if x["side"]=="LONG" else -1)*x["qty"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"],places=7)
    def test_real_q102_rolling_parity(self):
        q=P/"q102"
        a=read(q/"T05-real-96-clock-rolling-parity.json")
        b=read(q/"T05-d126-reconciled-screen.json")
        self.assertEqual(a["historyHours"],5400)
        self.assertEqual(a["fullNativeSelectorClocks"],96)
        self.assertEqual((a["readyClocks"],a["blockedClocks"]),(942,7818))
        self.assertFalse(a["fullAnnualReplay"]);self.assertFalse(a["orderAuthority"])
        self.assertEqual(len(a["parity"]),96)
        self.assertEqual([x["decisionTs"] for x in a["parity"]],[x["decisionTs"] for x in b["observations"]])
        for p,o in zip(a["parity"],b["observations"]):
            self.assertTrue(p["originalEqualsCanonicalCache"] and p["originalEqualsPriorCache"] and p["archivedSignalEqualsOriginal"])
            self.assertEqual(p["side"],o["signal"]["side"])
            self.assertEqual(p["symbol"],o["signal"].get("symbol"))
            self.assertEqual(p["family"],o["signal"].get("family"))
    def test_r21_v4_matched_m5_model(self):
        r=read(P/"T02-T03-M5-parity.json")
        self.assertEqual((r["r21Candidates"],r["v4R21Candidates"],r["matched"]),(390,390,390))
        self.assertTrue(r["candidateIdentityEqual"] and r["matchedPriceTimingFundingEqual"])
        self.assertFalse(r["priceTimingFundingDifferences"])
        a=read(P/"v4-strict-rank/T03-exit-summary.json")
        b=read(P/"v4-r21-m5-parity/T03-exit-summary.json")
        self.assertEqual(b["r21TimeExitModel"],"DEADLINE_M5_OPEN_COMPARISON")
        self.assertEqual(a["results"],b["results"])
        self.assertFalse(b["fullNativeBt"])
    def test_q102_rolling_bull(self):
        q=P/"q102-synthetic-rolling"
        s=read(q/"BULL-wallet/T05-wallet-summary.json")
        self.assertEqual((s["clocks"],s["candidateCount"]),(8760,728))
        self.assertTrue(s["completeAnnual"])
        self.assertFalse(s["fullNativeBt"])
        cursor=1759276800000; count=0
        files=sorted((q/"T05-BULL.json.BULL.monthly").glob("*.json"))
        self.assertEqual(len(files),12)
        for f in files:
            d=read(f)
            self.assertEqual(d["begin"],cursor)
            for x in d["records"]:
                self.assertEqual(x["decisionTs"],cursor)
                cursor+=3600000
                if x.get("signal") and x["signal"]["side"]:
                    self.assertEqual(x["signal"]["dataCutoffTs"],x["decisionTs"]-3600000)
                    count+=1
            self.assertEqual(d["finish"],cursor)
        self.assertEqual((cursor,count,d["parityChecks"]),(1790812800000,728,16))
        for r in s["results"]:
            d=read(q/"BULL-wallet"/f'T05-{r["bps"]}-{r["sizing"]}.json.gz')
            self.assertEqual(d["summary"],r);self.assertEqual(len(d["marks"]),105121)
            self.assertEqual(len(d["ledger"]),r["closed"])
            self.assertEqual(len(d["admission"]),728)
            self.assertTrue(r["ddLatched"])
            self.assertFalse(d["fundEvents"])
            for x in d["ledger"]:
                self.assertAlmostEqual(x["netPnl"],x["side"]*x["quantity"]*(x["exitPrice"]-x["entryPrice"])-x["entryFee"]-x["exitFee"],places=7)
    def test_integration_handoff_reference_index(self):
        import hashlib,subprocess
        h=P/"handoff"
        m=read(h/"handoff-manifest.json")
        raw=(h/"historical-candidate-reference-index.json.gz").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),m["historicalCandidateReferenceIndex"]["sha256"])
        d=read(h/"historical-candidate-reference-index.json.gz")
        self.assertEqual(len(d["rows"]),1578)
        self.assertEqual(len({x["id"] for x in d["rows"]}),1578)
        self.assertEqual(d["counts"],m["historicalCandidateReferenceIndex"]["counts"])
        self.assertEqual(d["evidenceCommit"],m["immutableEvidenceCommit"])
        self.assertEqual(d["periodUtc"],[1759276800000,1790812800000])
        self.assertFalse(d["sharedWalletComplete"])
        self.assertFalse(m["artificial"]["jointTapeCertified"])
        self.assertEqual(m["historicalSources"]["Q102"]["blockedClocks"],7818)
        self.assertEqual(sum(x.get("r21InsideV4",False) for x in d["rows"]),390)
        self.assertEqual(len(m["evidenceFiles"]),325)
        refs={}
        for x in d["rows"]:
            self.assertFalse(x["orderAuthority"])
            self.assertFalse(x["venueFillCertified"])
            self.assertEqual(x["sharedWalletAdmission"],"NOT_EVALUATED")
            ref=x["source"];p=ref["path"]
            self.assertEqual(ref["sha256"],m["evidenceFiles"][p]["sha256"])
            if p not in refs:
                blob=subprocess.check_output(["git","show","HEAD:docs/research/stable4-dd30-gpt01/"+p])
                self.assertEqual(hashlib.sha256(blob).hexdigest(),ref["sha256"])
                doc=json.loads(gzip.decompress(blob) if p.endswith(".gz") else blob)
                refs[p]=doc.get("models",doc.get("rows"))
            row=refs[p][ref["rowIndex"]]
            if x["runner"]=="V4":
                self.assertEqual(x["id"],"V4|"+row["key"])
                self.assertEqual(x["route"],row["candidate"]["route"])
            elif x["runner"]=="PENGU":
                self.assertEqual(x["id"],"PENGU|"+row["id"])
                self.assertEqual(x["requestedGrossModel"],1.0)
            else:
                self.assertEqual(x["decisionTs"],row["entryTs"])
                self.assertEqual(x["symbol"],row["signal"]["symbol"])
                self.assertEqual(x["requestedGrossModel"],row["signal"]["requestedGross"])
    def test_peer_common_acceptance_and_public_probe(self):
        import hashlib
        d=read(P/"handoff/peer-common-acceptance.json")
        self.assertEqual(d["periodUtc"],[1759276800000,1790812800000])
        self.assertEqual(d["candidateTotals"],{"PENGU":896,"Q102":5342})
        self.assertEqual(len(d["cases"]),6)
        self.assertEqual({x["regime"] for x in d["cases"]},{"BULL","BULL_PULLBACK","BEAR","RANGE","SQUEEZE","REVERSAL"})
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeBt"])
        self.assertFalse(d["peerBULLSixRunnerWallet"]["fullSevenRunnerBt"])
        for c in d["cases"]:
            self.assertEqual(c["decisionClocks"],{"PENGU":8760,"Q102":8760})
            self.assertEqual(c["nativeQ102ParityClocks"],16)
            self.assertEqual(c["peerV4R21NumericExactSymbols"],14)
            self.assertTrue(c["localScenarioSha256MatchesPeer"])
            self.assertEqual(len(c["files"]),2)
            self.assertEqual(len(c["receipts"]),2)
        x=d["asterPublicProbe"]
        raw=(P/x["path"]).read_bytes()
        self.assertEqual(hashlib.sha256(raw.replace(b"\r\n",b"\n")).hexdigest(),x["sha256"])
        p=json.loads(raw)
        self.assertFalse(p["sourceArchiveModified"])
        self.assertEqual(len(p["probes"]),32)
        self.assertEqual(sum(r["validInRange"] for r in p["probes"][::2]),2640)
        for a,b in zip(p["probes"][::2],p["probes"][1::2]):
            self.assertEqual(a["symbol"],b["symbol"])
            self.assertEqual(a["rows"],b["rows"])
        self.assertEqual((x["historicalReadyClocksUnchanged"],x["historicalBlockedClocksUnchanged"]),(942,7818))
    def test_peer_matrix_acceptance(self):
        d=read(P/"handoff/peer-matrix-acceptance.json")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeBt"])
        self.assertFalse(d["venueFillCertified"])
        self.assertEqual(d["periodUtc"],[1759276800000,1790812800000])
        for key,drift in [("sixRunnerZeroBasis",2244),("sevenRunnerSyntheticBasis",3143)]:
            m=d[key]
            self.assertEqual((m["cases"],m["verifiedFiles"],m["flatCashReconciledCases"]),(24,12,24))
            self.assertEqual(m["admissionsAfterObservedRunnerDD30"],0)
            self.assertEqual(m["markGrossDriftRows"],drift)
            self.assertEqual(m["runnerDd30OvershootCases"],24)
            self.assertEqual(m["portfolioDd30OvershootCases"],24)
            self.assertEqual(len({(x["regime"],x["bps"],x["mode"]) for x in m["rows"]}),24)
            for x in m["rows"]:
                self.assertTrue(x["cashReconciledWhenFlat"])
                self.assertEqual(x["terminalOpen"],0)
                self.assertTrue(any(v>.30 for v in x["runnerMaxDd"].values()))
        q=d["historicalQ102"]
        self.assertEqual((q["asterReady"],q["asterBlocked"],q["binanceReferenceReady"]),(942,7818,8760))
        self.assertFalse(q["binanceIsAdoptedSource"])
    def test_v4_native_timing_gap_audit(self):
        import subprocess,hashlib
        d=read(P/"handoff/v4-native-timing-gap-audit.json")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeBt"])
        self.assertFalse(d["actualPollingCertified"])
        self.assertEqual((d["entryWindowMs"],d["defaultWaitAfterTickMs"],d["minimumConfiguredWaitMs"]),(900000,60000,15000))
        self.assertTrue(d["knownIssue"]["classificationMismatch"])
        self.assertFalse(d["knownIssue"]["productionSourceChanged"])
        self.assertEqual(d["totals"],{"arms":28,"multiEntryClocks":942,"entriesRequiringLaterTickAtMinimum":985,"maxEntriesAtOneClock":3})
        for p,h in d["sourcePins"].items():
            b=subprocess.check_output(["git","show",d["baseSourceCommit"]+":"+p])
            self.assertEqual(hashlib.sha256(b).hexdigest(),h)
        self.assertEqual(len(d["cases"]),28)
        for x in d["cases"]:
            self.assertEqual(x["entriesRequiringLaterTickAtMinimum"],x["modeledEntries"]-x["distinctEntryClocks"])
            self.assertFalse(x["actualPollingCertified"])
    def test_q102_all_ready_canonical_and_training_prefix(self):
        import hashlib,subprocess
        a=read(P/"q102-all-ready-canonical/T05-ready-clock-canonical-selector.json")
        p=read(P/"q102/T05-cache-source-prefix-equivalence.json")
        self.assertEqual((a["readyClocks"],a["blockedClocks"],a["screenedClocksNowEvaluated"],a["candidates"]),(942,7818,846,38))
        self.assertEqual((p["readyClocks"],p["blockedClocks"],p["symbolClockWindowChecks"],p["monthSymbolChecks"]),(942,7818,18840,40))
        self.assertEqual((p["nativeFeatureLookbackHours"],p["monthlyTrainingDays"],p["monthlyPrefixHours"],p["rollingHours"]),(336,180,4656,5400))
        self.assertTrue(p["nativeCodeUnchangedExceptImportsAndMonthlyMemoization"])
        self.assertFalse(p["directNativeAllReadyCertified"])
        self.assertFalse(a["fullAnnualReplay"]);self.assertFalse(a["orderAuthority"])
        q=read(P/"q102/T05-d126-reconciled-screen.json")
        native={x["decisionTs"]:x["signal"] for x in q["observations"]}
        self.assertEqual(len(native),96)
        self.assertEqual(len(a["rows"]),942)
        self.assertEqual([x["decisionTs"] for x in a["rows"]],[x["decisionTs"] for x in q["rawScreens"]])
        self.assertEqual(sum(x["signal"]["side"]!=0 for x in a["rows"]),38)
        for x in a["rows"]:
            t=x["decisionTs"]
            self.assertEqual(x["signal"]["dataCutoffTs"],t-3600000)
            if t in native:
                self.assertTrue(x["archivedDirectNative"])
                self.assertEqual(x["signal"],native[t])
            else:
                self.assertFalse(x["archivedDirectNative"])
                self.assertEqual(x["signal"]["side"],0)
        self.assertEqual(sum(x["decisionClocks"] for x in p["rows"]),18840)
        self.assertTrue(all(x["allRollingWindowsContainExactPrefix"] and x["prefixRows"]==4656 for x in p["rows"]))
        for f,h in p["sourcePins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",p["sourceCommit"]+":"+f])).hexdigest(),h)
    def test_final_offline_handoff_addendum(self):
        import hashlib,subprocess,math
        d=read(P/"handoff/final-offline-handoff-addendum.json")
        self.assertEqual(d["status"],"CORE_RESEARCH_EVIDENCE_SEALED_CERTIFICATION_BLOCKED")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["releaseRecommended"])
        self.assertFalse(d["fullNativeBt"]);self.assertFalse(d["venueFillCertified"])
        self.assertEqual(d["baselineModifiedFiles"],0)
        self.assertEqual(d["candidateCounts"],{"V4":1464,"PENGU":76,"Q102":38})
        self.assertEqual(d["r21SubsetOfV4"],390)
        self.assertEqual((d["t16CrossBranchHashesVerified"],d["t16OfficialReceiptHashesVerified"]),(37,14))
        self.assertEqual(d["q102"]["fullMemoizedSelectorClocks"],942)
        self.assertEqual(d["q102"]["directNativeClocksCertified"],96)
        self.assertEqual(d["q102"]["historicalBlocked"],7818)
        self.assertEqual(d["v52Inventory"]["notAcquiredFiles"],87578)
        self.assertEqual(d["annualPartialDiagnostic"]["modelReady"],1750)
        self.assertEqual(d["annualPartialDiagnostic"]["fundingEvents"],7043)
        self.assertEqual(len(d["annualPartialDiagnostic"]["results"]),4)
        for x in d["annualPartialDiagnostic"]["results"]:
            self.assertEqual(x["terminalOpen"],1)
            self.assertTrue(math.isclose(x["terminalCash"]+x["terminalUnrealized"],x["finalEquity"],abs_tol=1e-6))
            self.assertTrue(math.isclose(x["openFunding"]-x["openEntryFee"],x["openCashAdjustment"],abs_tol=1e-6))
        for ref,h in d["inputPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",ref])).hexdigest(),h,ref)
        self.assertEqual(len(d["blockers"]),6)
    def test_q102_direct_native_checkpoints(self):
        import hashlib,subprocess
        folder=P/"q102-direct-native-checkpoint"
        d=read(folder/"T05-direct-native-progress.json")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullAnnualReplay"])
        self.assertFalse(d["venueFillCertified"])
        self.assertEqual((d["readyClocks"],d["blockedClocks"],d["priorDirectNativeClocks"]),(942,7818,96))
        n=d["additionalDirectNativeClocks"]
        self.assertGreaterEqual(n,8);self.assertLessEqual(n,846)
        self.assertEqual(d["totalDirectNativeClocks"],96+n)
        self.assertEqual(d["remainingReadyClocks"],846-n)
        self.assertEqual(d["fullReadyNativeParity"],n==846)
        pinfields=["sourceCommit","sourcePins","canonicalEvidenceCommit","canonicalSha256","inputLedgerSha256","coverageSha256","direct96Sha256","scriptSha256"]
        def sha(b):return hashlib.sha256(b).hexdigest()
        raw=subprocess.check_output(["git","show",d["canonicalEvidenceCommit"]+":docs/research/stable4-dd30-gpt01/q102-all-ready-canonical/T05-ready-clock-canonical-selector.json"])
        self.assertEqual(sha(raw),d["canonicalSha256"])
        a=json.loads(raw)
        pending=[x for x in a["rows"] if not x["archivedDirectNative"]]
        self.assertEqual(len(pending),846)
        self.assertEqual(len(d["checkpoints"]),n)
        for i,ref in enumerate(d["checkpoints"]):
            p=folder/"checkpoints"/f"{i:04d}.json"
            raw=p.read_bytes().replace(b"\r\n",b"\n")
            self.assertEqual(sha(raw),ref["sha256"])
            x=json.loads(raw)
            self.assertEqual(x["pin"],{k:d[k] for k in pinfields})
            self.assertEqual((x["index"],ref["index"]),(i,i))
            self.assertEqual(x["decisionTs"],pending[i]["decisionTs"])
            self.assertEqual(ref["decisionTs"],x["decisionTs"])
            self.assertEqual(x["signal"],pending[i]["signal"])
            self.assertEqual(x["signal"]["side"],0)
            self.assertTrue(x["equal"]);self.assertFalse(x["orderAuthority"])
        for f,h in d["sourcePins"].items():
            self.assertEqual(sha(subprocess.check_output(["git","show",d["sourceCommit"]+":"+f])),h)
        script=P.parents[2]/"scripts/research/gpt01-q102-direct-native-checkpoint.ts"
        self.assertEqual(sha(script.read_bytes().replace(b"\r\n",b"\n")),d["scriptSha256"])
    def test_q102_binance_separate_source_intake(self):
        import hashlib,subprocess
        d=read(P/"q102/T05-binance-separated-data-intake.json")
        self.assertEqual(d["baseCommit"],"41a7674285f6db85714d7030beac9c7c458655ff")
        self.assertEqual(d["periodUtc"],[1759276800000,1790812800000])
        self.assertEqual((d["symbolCount"],d["historyHours"],d["binanceReadyClocks"],d["binanceBlockedClocks"]),(20,5400,8760,0))
        self.assertEqual(d["symbolHourRows"],283200)
        self.assertEqual(d["febAddedBars"],4752)
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["nativeAsterBt"])
        self.assertFalse(d["signalEvaluationComplete"]);self.assertFalse(d["venueFillCertified"])
        self.assertFalse(d["sourcePolicy"]["mixedVenueH1"])
        self.assertEqual(d["sourcePolicy"]["comparisonH1"],"BINANCE_ONLY_CONTIGUOUS")
        self.assertEqual(d["sourcePolicy"]["asterExecutionPrices"],"ASTER_ONLY_IF_AVAILABLE")
        raw=subprocess.check_output(["git","show",d["peerCommit"]+":docs/research/gpt03-data-infrastructure/binance-q102-feb-reference.json"])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),d["peerReferenceSha256"])
        peer=json.loads(raw)
        self.assertEqual(d["marketManifestSha256"],peer["marketManifestSha256"])
        self.assertEqual([x["symbol"] for x in d["rows"]],[x["symbol"] for x in peer["symbols"]])
        for x,y in zip(d["rows"],peer["symbols"]):
            self.assertEqual(x["binanceBaseH1Sha256"],y["sourceH1Sha256"])
            self.assertEqual(x["febAddedBars"],y["additionalWarmupRows"])
            self.assertEqual(x["binanceH1Rows"],14160)
            self.assertEqual(x["binanceReadyClocks"],8760)
            self.assertEqual(x["asterValidM5Bars"]+x["asterMissingOrInvalidM5Bars"],105120)
            self.assertGreaterEqual(x["asterPositiveFirstAndFollowingOpenClocks"],0)
            self.assertLessEqual(x["asterPositiveFirstAndFollowingOpenClocks"],8759)
    def test_q102_aster_first_gap_data(self):
        import hashlib
        d=read(P/"q102/T05-aster-first-binance-gap-data.json")
        self.assertEqual(d["policy"],"ASTER_VALID_FIRST_BINANCE_ONLY_MISSING_OR_INVALID")
        self.assertEqual(d["periodUtc"],[1759276800000,1790812800000])
        self.assertEqual((d["symbolCount"],d["seriesCount"],d["allUniverseHistoryReadyClocks"],d["missingClocks"]),(20,40,8760,0))
        self.assertFalse(d["nativeAsterBt"]);self.assertFalse(d["modelBtExecuted"])
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["venueFillCertified"])
        self.assertEqual(d["outputSchema"][-1],"sourceVenue")
        self.assertEqual(sum(d["annualCounts"]["1h"].values()),175200)
        self.assertEqual(sum(d["annualCounts"]["5m"].values()),2102400)
        self.assertEqual(sum(d["warmupH1Counts"].values()),108000)
        self.assertEqual(d["annualCounts"]["1h"]["MISSING"],0)
        self.assertEqual(d["annualCounts"]["5m"]["MISSING"],0)
        self.assertEqual(d["warmupH1Counts"]["MISSING"],0)
        raw=(P/"q102/T05-binance-separated-data-intake.json").read_bytes().replace(b"\r\n",b"\n")
        self.assertEqual(hashlib.sha256(raw).hexdigest(),d["sourceIntakeSha256"])
        intake=json.loads(raw);by={x["symbol"]:x for x in intake["rows"]}
        self.assertEqual(d["marketManifestSha256"],intake["marketManifestSha256"])
        self.assertEqual(len({(x["symbol"],x["interval"]) for x in d["rows"]}),40)
        for x in d["rows"]:
            h=x["interval"]=="1h";step=3600000 if h else 300000
            self.assertEqual(x["expectedBars"],14160 if h else 105120)
            c=x["counts"];lo,hi=x["periodUtc"]
            self.assertEqual(sum(v for k,v in c.items() if not k.endswith("zero_volume")),x["expectedBars"])
            self.assertEqual(sum((b-a)//step for a,b in x["binanceFallbackRangesUtc"]),c.get("annual_BINANCE",0)+c.get("warmup_BINANCE",0))
            self.assertTrue(all(lo<=a<b<=hi and a%step==b%step==0 for a,b in x["binanceFallbackRangesUtc"]))
            self.assertEqual(x["invalidBinanceBars"],0)
            if h:self.assertEqual(x["binanceInputSha256"],by[x["symbol"]]["binancePreparedSha256"])
            else:
                self.assertEqual(x["asterInputSha256"],by[x["symbol"]]["asterM5Sha256"])
                self.assertEqual(c.get("annual_ASTER",0),by[x["symbol"]]["asterValidM5Bars"])
    def test_q102_aster_first_annual_reference(self):
        import hashlib
        sha=lambda b:hashlib.sha256(b).hexdigest()
        folder=P/"q102-aster-first-selector"
        d=read(folder/"T05-mixed-selector-progress.json")
        self.assertTrue(d["completeAnnualCandidateModel"]);self.assertFalse(d["fullNativeBt"]);self.assertFalse(d["orderAuthority"])
        self.assertEqual(d["counts"],{"clocks":8760,"fullMemoizedCalls":1617,"screenOnly":7143,"directNativeParityChecks":24,"positiveCandidates":459,"asterOpenCandidates":404,"binanceOpenCandidates":55,"commonReferenceEqual":942,"commonReferenceDifferent":0,"clocksWithFallbackHistory":7818})
        self.assertEqual(len(d["checkpoints"]),12)
        records=[]
        for m in d["checkpoints"]:
            p=folder/"monthly"/m["name"];self.assertEqual(sha(p.read_bytes()),m["sha256"])
            q=read(p);self.assertEqual(q["pin"],d["pin"]);self.assertEqual(len(q["records"]),m["rows"])
            records.extend(q["records"])
        self.assertEqual([x["decisionTs"] for x in records],list(range(1759276800000,1790812800000,3600000)))
        expected={x["decisionTs"]:x["signal"] for x in records if x.get("signal") and x["signal"]["side"]}
        self.assertEqual(len(expected),459)
        for x in records:
            if x.get("signal"):self.assertEqual(x["signal"]["dataCutoffTs"],x["decisionTs"]-3600000)
            else:self.assertFalse(x["highVolRawGridSymbols"]);self.assertFalse(x["s34CandidateIds"])
        folder=P/"q102-aster-first-exits";s=read(folder/"T05-independent-exit-summary.json")
        self.assertEqual(s["selectorSha256"],sha((P/"q102-aster-first-selector/T05-mixed-selector-progress.json").read_bytes().replace(b"\r\n",b"\n")))
        p=folder/"T05-independent-exits.json.gz";self.assertEqual(sha(p.read_bytes()),s["tapeSha256"])
        rows=read(p)["rows"]
        self.assertEqual({x["decisionTs"]:x["signal"] for x in rows},expected)
        self.assertEqual(s["counts"]["status"],{"FIRST_CONFIRMED_M5_ZERO_VOLUME":132,"MODELED_EXIT_NOT_FILL":292,"STUDY_END_OPEN_POSITION":1,"TIME_EXIT_PRICE_UNAVAILABLE":34})
        self.assertEqual((s["counts"]["asterEntryModels"],s["counts"]["binanceEntryModels"],s["counts"]["mixedHoldingModels"],s["counts"]["fundingEvents"]),(272,55,0,1008))
        for r in rows:
            self.assertTrue(r["modelOnly"])
            for f in r["fundingEvents"]:
                self.assertLess(f["markTs"],f["sourceTs"])
                self.assertAlmostEqual(f["cashflowPerUnit"],-r["signal"]["side"]*f["rate"]*f["markProxy"])
        folder=P/"q102-aster-first-wallet";w=read(folder/"T05-wallet-summary.json")
        self.assertEqual(w["exitTapeSha256"],s["tapeSha256"]);self.assertFalse(w["fullNativeBt"])
        self.assertEqual(len(w["results"]),4)
        for q in w["results"]:
            name=f'T05-{q["bps"]}-{q["sizing"]}.json.gz'
            p=folder/name;self.assertEqual(sha(p.read_bytes()),w["ledgerPins"][name])
            x=read(p);self.assertEqual(x["summary"],q)
            self.assertEqual((q["entered"],q["closed"],q["wins"]),(7,6,3))
            self.assertTrue(q["unresolved"]);self.assertIsNone(q["terminalMarkedEquity"])
            self.assertEqual(q["unresolvedReason"]["symbol"],"UNIUSDT")
            self.assertEqual(q["unresolvedReason"]["status"],"TIME_EXIT_PRICE_UNAVAILABLE")
            self.assertEqual(q["admissionCounts"]["UNRESOLVED_POSITION_LATCH"],433)
            self.assertEqual(len(x["admission"]),459);self.assertEqual(len(x["marks"]),105121)
            self.assertIsNone(x["marks"][-1]["equity"])
            self.assertAlmostEqual(sum(r["netPnl"] for r in x["ledger"]),q["closedNetPnl"])
            self.assertAlmostEqual(sum(f["amount"] for f in x["fundEvents"]),q["fundingCashflow"])
    def test_q102_aster_first_overdue_reference(self):
        import hashlib
        sha=lambda b:hashlib.sha256(b).hexdigest()
        a=read(P/"q102-aster-first-exits/T05-independent-exits.json.gz")["rows"]
        folder=P/"q102-aster-first-overdue-exits"
        s=read(folder/"T05-independent-exit-summary.json")
        p=folder/"T05-independent-exits.json.gz"
        self.assertEqual(sha(p.read_bytes()),s["tapeSha256"])
        b=read(p)["rows"]
        self.assertEqual(len(a),459);self.assertEqual(len(b),459)
        self.assertFalse(s["orderAuthority"]);self.assertFalse(s["venueFillCertified"])
        delays=[]
        for x,y in zip(a,b):
            self.assertEqual(x["decisionTs"],y["decisionTs"])
            self.assertEqual(x["signal"],y["signal"])
            if x!=y:
                self.assertEqual(x["exit"]["status"],"TIME_EXIT_PRICE_UNAVAILABLE")
                self.assertEqual(y["exit"]["reason"],"TIME_OVERDUE_FIRST_POSITIVE_M5_CLOSE")
                self.assertEqual(x["exit"]["entryPrice"],y["exit"]["entryPrice"])
                self.assertEqual(x["exit"]["modelEntryTs"],y["exit"]["modelEntryTs"])
                delay=(y["exit"]["exitTs"]-x["exit"]["observedThrough"])//60000
                self.assertGreaterEqual(delay,5);self.assertLessEqual(delay,60)
                delays.append(delay)
        self.assertEqual(len(delays),34)
        self.assertEqual(s["counts"]["status"],{"FIRST_CONFIRMED_M5_ZERO_VOLUME":132,"MODELED_EXIT_NOT_FILL":326,"STUDY_END_OPEN_POSITION":1})
        self.assertEqual(s["counts"]["fundingEvents"],1009)
        folder=P/"q102-aster-first-overdue-wallet";w=read(folder/"T05-wallet-summary.json")
        self.assertEqual(w["exitTapeSha256"],s["tapeSha256"]);self.assertFalse(w["orderAuthority"]);self.assertFalse(w["fullNativeBt"])
        expected={(10,"FIXED_INITIAL"):(26226.403233667825,19.826315433832765,112),(10,"CURRENT_EQUITY"):(39946.558549392896,29.429564053185477,112),(30,"FIXED_INITIAL"):(22312.864301937552,23.1132809412389,108),(30,"CURRENT_EQUITY"):(25905.109127353626,31.58573935405544,108)}
        for q in w["results"]:
            name=f'T05-{q["bps"]}-{q["sizing"]}.json.gz'
            p=folder/name;self.assertEqual(sha(p.read_bytes()),w["ledgerPins"][name])
            x=read(p);self.assertEqual(x["summary"],q)
            e,dd,wins=expected[(q["bps"],q["sizing"])]
            self.assertAlmostEqual(q["terminalMarkedEquity"],e)
            self.assertAlmostEqual(q["maxObservedDdPct"],dd)
            self.assertEqual((q["closed"],q["wins"]),(170,wins))
            self.assertEqual(q["closedByEntryVenue"],{"ASTER":140,"BINANCE":30})
            self.assertFalse(q["unresolved"]);self.assertEqual(len(x["marks"]),105121)
            self.assertAlmostEqual(sum(r["netPnl"] for r in x["ledger"]),q["closedNetPnl"])
            self.assertAlmostEqual(sum(f["amount"] for f in x["fundEvents"]),q["fundingCashflow"])
            self.assertTrue(all(y["reason"]!="MODEL_ENTER" or q["firstDDCrossing"] is None or y["ts"]<=q["firstDDCrossing"] for y in x["admission"]))
    def test_q102_parallel_handoff_acceptance(self):
        import hashlib,subprocess
        d=read(P/"handoff/peer-q102-mixed-handoff-acceptance.json")
        self.assertEqual((d["independentDataRowsVerified"],d["independentSeriesVerified"]),(2385600,40))
        self.assertEqual((d["oldNativeSignalsPreserved"],d["newCandidates"],d["additionalCandidates"]),(38,459,421))
        self.assertEqual((d["jointUniqueCandidates"],d["jointStrictMappingsVerified"],d["strictPeerPinsVerified"]),(2886,459,16))
        self.assertEqual((d["strictUnknownArms"],d["strictFirstUnknownTs"]),(8,1760159400000))
        self.assertEqual((d["overdueOnlyChanged"],d["overdueUnchanged"]),(34,425))
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeBt"]);self.assertFalse(d["releaseRecommended"])
        self.assertEqual(len({x["candidateId"] for x in d["overdueDeltas"]}),34)
        for x in d["overdueDeltas"]:
            self.assertTrue(5<=x["delayMinutes"]<=60)
            self.assertEqual(x["referenceExitTs"]-x["strictUnknownFrom"],(x["delayMinutes"]-5)*60000)
        for ref,h in d["inputPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",ref])).hexdigest(),h)
    def test_q102_mixed_loss_and_fixed_direction_attribution(self):
        import hashlib,subprocess,math
        a=read(P/"handoff/q102-mixed-loss-attribution.json")
        b=read(P/"handoff/q102-mixed-direction-diagnostic.json")
        self.assertFalse(a["orderAuthority"]);self.assertFalse(b["orderAuthority"])
        self.assertFalse(a["releaseRecommended"]);self.assertFalse(b["releaseRecommended"])
        self.assertEqual((a["candidateCount"],b["candidateCount"],b["peerFeatureValuesMatched"]),(459,459,228))
        self.assertEqual(len({x["decisionTs"] for x in b["records"]}),459)
        for x in b["records"]:self.assertEqual(x["dataCutoffTs"],x["decisionTs"]-3600000)
        for ref,h in b["inputPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",ref])).hexdigest(),h)
        for ref,h in a["inputPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",a["sourceCommit"]+":docs/research/stable4-dd30-gpt01/"+ref])).hexdigest(),h)
        self.assertEqual(len(a["results"]),4);self.assertEqual(len(b["arms"]),4)
        for x,y in zip(a["results"],b["arms"]):
            self.assertEqual((x["bps"],x["sizing"]),(y["bps"],y["sizing"]))
            t=x["total"];self.assertEqual(t["closed"],170)
            self.assertAlmostEqual(t["pricePnl"]-t["fees"]+t["funding"],t["netPnl"])
            for g in x["groups"].values():
                self.assertEqual(sum(z["closed"] for z in g.values()),170)
                self.assertAlmostEqual(sum(z["netPnl"] for z in g.values()),t["netPnl"])
            dd=x["drawdownBridge"]
            self.assertAlmostEqual(dd["cashDelta"]+dd["troughUnrealized"]-dd["peakUnrealized"],dd["troughEquity"]-dd["peakEquity"])
            self.assertAlmostEqual(dd["exitPricePnlLessExitFees"]-dd["entryFees"]-dd["terminalOpenEntryFee"]+dd["funding"],dd["cashDelta"])
            self.assertAlmostEqual(100*(1-dd["troughEquity"]/dd["peakEquity"]),dd["maxDdPct"])
            for v in ("ASTER","BINANCE","MIXED"):
                g=[y["groups"][v+"/"+s] for s in ("ALIGNED","NOT_ALIGNED","UNKNOWN")]
                self.assertEqual(sum(z["closed"] for z in g),170)
                self.assertAlmostEqual(sum(z["netPnl"] for z in g),t["netPnl"])
        x=a["results"][-1]
        self.assertEqual(x["total"]["wins"],108)
        self.assertEqual(x["groups"]["exitReason"]["HARD_STOP"]["closed"],12)
        self.assertEqual(b["arms"][-1]["groups"]["MIXED/ALIGNED"]["wins"],25)
    def test_v4_p91_historical_loss_attribution(self):
        import hashlib,subprocess
        d=read(P/"handoff/v4-p91-historical-loss-attribution.json")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["releaseRecommended"])
        self.assertEqual(len(d["results"]),8)
        self.assertEqual(sum(x["total"]["closed"] for x in d["results"]),319)
        for p,h in d["inputPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",d["sourceCommit"]+":docs/research/stable4-dd30-gpt01/"+p])).hexdigest(),h)
        for x in d["results"]:
            t=x["total"];s=x["summary"];b=x["drawdownBridge"]
            self.assertEqual(t["closed"],s["closed"]);self.assertEqual(t["wins"],s["wins"])
            self.assertAlmostEqual(t["pricePnl"]-t["fees"]+t["funding"],t["netPnl"])
            self.assertAlmostEqual(10000+t["netPnl"],s["terminalMarkedEquity"])
            self.assertAlmostEqual(b["cashDelta"]+b["troughUnrealized"]-b["peakUnrealized"],b["troughEquity"]-b["peakEquity"])
            self.assertAlmostEqual(b["exitPricePnlLessExitFees"]-b["entryFees"]+b["funding"],b["cashDelta"])
            self.assertAlmostEqual(100*(1-b["troughEquity"]/b["peakEquity"]),s["maxObservedDdPct"])
            for g in x["groups"].values():
                self.assertEqual(sum(z["closed"] for z in g.values()),t["closed"])
                self.assertAlmostEqual(sum(z["netPnl"] for z in g.values()),t["netPnl"])
        v=next(x for x in d["results"] if x["runner"]=="V4" and x["bps"]==30 and x["sizing"]=="CURRENT_EQUITY")
        p=next(x for x in d["results"] if x["runner"]=="PENGU" and x["bps"]==30 and x["sizing"]=="CURRENT_EQUITY")
        self.assertGreater(v["drawdownBridge"]["cashDelta"],0)
        self.assertEqual(v["groups"]["symbol"]["ATOMUSDT"]["closed"],3)
        self.assertEqual(p["groups"]["reason"]["RECOVERY_V8_HARD_STOP"]["closed"],11)
        self.assertEqual(p["groups"]["reason"]["LONG_HARD_STOP"]["closed"],3)
    def test_core_remaining_proof_audit(self):
        import hashlib,subprocess
        d=read(P/"handoff/core-remaining-proof-audit.json")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeBt"]);self.assertFalse(d["releaseRecommended"])
        for ref,h in d["inputPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",ref])).hexdigest(),h)
        v=d["v4"];self.assertTrue(v["patchCheck"]);self.assertEqual(v["peerFixturePassed"],10)
        self.assertEqual(v["entryWindowMs"],900000);self.assertFalse(v["actualPollingCertified"]);self.assertFalse(v["productionChanged"])
        p=d["pengu"];self.assertEqual(p["officialTradeRowsAllStrategies"],193);self.assertEqual(p["officialIncomeRowsAllStrategies"],560)
        self.assertEqual(p["unclassifiedTradeRowsAllStrategies"],0);self.assertFalse(p["ownerAttested"]);self.assertFalse(p["actualP91FillParityCertified"])
        self.assertFalse(d["official"]["mtmCertified"])
    def test_p91_single_gap_historical_parity(self):
        import hashlib,subprocess
        folder=P/"p91-single-gap"
        d=read(folder/"T04-single-gap-parity.json")
        self.assertEqual((d["recoveredClocks"],d["unchangedReadyClocks"],d["unchangedModels"],d["newModels"]),(926,7834,76,4))
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeBt"]);self.assertFalse(d["venueFillCertified"])
        for n,h in d["originalPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",d["sourceCommit"]+":docs/research/stable4-dd30-gpt01/p91-strict/"+n])).hexdigest(),h)
        for n,h in d["newPins"].items():
            raw=(folder/n).read_bytes()
            if not n.endswith(".gz"):raw=raw.replace(b"\r\n",b"\n")
            self.assertEqual(hashlib.sha256(raw).hexdigest(),h)
        s=read(folder/"T04-summary.json")
        self.assertEqual(s["statusCounts"],{"NO_ENTRY":8680,"MODEL_ENTRY_CANDIDATE":80})
        self.assertEqual(len(d["arms"]),4)
        for a in d["arms"]:
            self.assertTrue(a["after"]["ddLatched"])
            self.assertGreater(a["after"]["maxObservedDdPct"],30)
            self.assertLess(a["equityDelta"],0)
        self.assertEqual(read(folder/"intake.json")["validAsterRowsChanged"],0)
    def test_p91_recovered_calendar_path_attribution(self):
        import hashlib,subprocess
        d=read(P/"handoff/p91-recovered-calendar-path-attribution.json")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["releaseRecommended"])
        self.assertEqual(len(d["results"]),4)
        for n,h in d["inputPins"].items():
            self.assertEqual(hashlib.sha256(subprocess.check_output(["git","show",d["sourceCommit"]+":docs/research/stable4-dd30-gpt01/p91-single-gap/"+n])).hexdigest(),h)
        for a in d["results"]:
            self.assertEqual((a["recoveredAdmitted"],a["recoveredOccupied"]),(3,1))
            self.assertGreater(a["recoveredClosedNetPnl"],0)
            self.assertLess(a["preexistingCandidateClosedNetPnl"],0)
            self.assertAlmostEqual(10000+a["recoveredClosedNetPnl"]+a["preexistingCandidateClosedNetPnl"],a["finalEquity"])
            self.assertGreater(a["trough"]["dd"],.30)
    def test_v4_single_btc_gap_recovery(self):
        import hashlib,subprocess
        folder=P/"v4-single-btc-gap"
        d=read(folder/"T03-gap-reconciliation.json")
        self.assertFalse(d["orderAuthority"]);self.assertFalse(d["fullNativeBt"])
        self.assertEqual((d["recoveredClocks"],d["newObservationCount"],d["recoveredUnique"],d["additionalUnique"],d["previousLateCandidateRecovered"],d["unionUnique"],d["remainingPriorNativeErrorClocks"]),(81,35,18,17,1,1481,34))
        raw=(folder/"T03-gap-recovery.json.gz").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),d["recoverySha256"])
        x=read(folder/"T03-gap-recovery.json.gz")
        self.assertEqual((x["recoveredClocks"],x["blockedClocks"],x["validAsterRowsChanged"]),(81,0,0))
        self.assertEqual(x["replacementTimestampMs"],1757768400000)
        self.assertEqual(sum(len(r.get("candidates",[])) for r in x["records"]),35)
        self.assertTrue(all(r["sourceCutoffTs"]==r["t"]-3600000 for r in x["records"]))
        self.assertEqual(len({r["key"] for r in d["candidateEntries"]}),18)
        old=subprocess.check_output(["git","show",d["sourceCommit"]+":docs/research/stable4-dd30-gpt01/v4-entry/T03-unique-candidates.json.gz"])
        self.assertEqual(hashlib.sha256(old).hexdigest(),d["priorCandidateSha256"])
    def test_q102_full_ready_direct_completion(self):
        d=read(P/"q102-direct-native-checkpoint/T05-direct-native-progress.json")
        self.assertTrue(d["fullReadyNativeParity"])
        self.assertEqual((d["totalDirectNativeClocks"],d["additionalDirectNativeClocks"],d["remainingReadyClocks"]),(942,846,0))
        self.assertFalse(d["fullAnnualReplay"]);self.assertFalse(d["venueFillCertified"])
if __name__=="__main__":unittest.main()
