"""Pure validators for WolfEdge's read-only analysis.v1 envelope."""
from __future__ import annotations
import datetime as dt
import math
from collections.abc import Mapping
from typing import Any

CONTRACT_VERSION="analysis.v1"
ENUMS={
 "sport":{"SOC","NBA"},
 "analysis_status":{"available","provisional","no_market_signal","abstained","not_evaluable"},
 "identity_status":{"verified","partial","conflict","unresolved"},
 "execution_mode":{"shadow","operational_legacy","research"},
 "calibration_status":{"validated","uncalibrated","not_applicable","unknown"},
 "domain_status":{"in_domain","out_of_domain","unknown"},
 "coverage_status":{"complete","partial","unknown","failed"},
 "measure":{"probability","expected_value","distribution","mean","interval"},
 "market_status":{"observed","stale","missing","synthetic","not_comparable"},
 "evaluation_status":{"evaluated_oos","insufficient_oos","not_evaluable","not_run"},
}

def _obj(value:Any,path:str)->Mapping:
 if not isinstance(value,Mapping): raise ValueError(f"{path} must be an object")
 return value

def _enum(value:Any,key:str,path:str)->None:
 if not isinstance(value,str) or value not in ENUMS[key]: raise ValueError(f"{path} has invalid value")

def _str(value:Any,path:str)->None:
 if not isinstance(value,str) or not value.strip(): raise ValueError(f"{path} must be a non-empty string")

def _time(value:Any,path:str,nullable:bool=False):
 if value is None and nullable:return None
 if isinstance(value,str):
  try:value=dt.datetime.fromisoformat(value.replace("Z","+00:00"))
  except ValueError as exc:raise ValueError(f"{path} must be ISO-8601") from exc
 if not isinstance(value,dt.datetime) or value.tzinfo is None or value.utcoffset() is None:
  raise ValueError(f"{path} must be timezone-aware")
 return value.astimezone(dt.timezone.utc)

def _number(value:Any,path:str)->float:
 if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(float(value)):
  raise ValueError(f"{path} must be finite numeric")
 return float(value)

def validate_analysis_envelope(envelope:Mapping[str,Any])->None:
 data=_obj(envelope,"envelope")
 required={"contract_version","analysis_id","match","sport","analysis_status","decision","model","temporal","coverage","estimates","context","market","uncertainty","evaluation","generated_at"}
 missing=required-data.keys()
 if missing:raise ValueError("missing required fields: "+", ".join(sorted(missing)))
 if data["contract_version"]!=CONTRACT_VERSION:raise ValueError("unsupported contract_version")
 _str(data["analysis_id"],"analysis_id");_enum(data["sport"],"sport","sport");_enum(data["analysis_status"],"analysis_status","analysis_status")
 _time(data["generated_at"],"generated_at")
 match=_obj(data["match"],"match");_enum(match.get("identity_status"),"identity_status","match.identity_status")
 if not isinstance(match.get("provider_ids"),list):raise ValueError("match.provider_ids must be a list")
 cid=match.get("canonical_match_id")
 if cid is not None and (isinstance(cid,bool) or not isinstance(cid,(str,int))):raise ValueError("invalid canonical_match_id")
 model=_obj(data["model"],"model")
 for field,key in (("execution_mode","execution_mode"),("calibration_status","calibration_status"),("domain_status","domain_status")):_enum(model.get(field),key,"model."+field)
 _str(model.get("engine_family"),"model.engine_family");_str(model.get("engine_version"),"model.engine_version")
 if model["calibration_status"]=="validated":
  _str(model.get("calibration_version"),"model.calibration_version");_str(model.get("calibration_scope"),"model.calibration_scope")
 temporal=_obj(data["temporal"],"temporal")
 cutoff=_time(temporal.get("feature_cutoff"),"temporal.feature_cutoff",True)
 predicted=_time(temporal.get("predicted_at"),"temporal.predicted_at",True)
 kickoff=_time(temporal.get("kickoff_at"),"temporal.kickoff_at",True)
 integrity=temporal.get("temporal_integrity")
 if not isinstance(integrity,bool):raise ValueError("temporal.temporal_integrity must be boolean")
 if integrity and (cutoff is None or predicted is None or kickoff is None or cutoff>=kickoff or predicted>=kickoff or predicted<cutoff):
  raise ValueError("invalid pre-game temporal ordering")
 coverage=_obj(data["coverage"],"coverage");_enum(coverage.get("overall_status"),"coverage_status","coverage.overall_status")
 if not isinstance(coverage.get("domains"),list):raise ValueError("coverage.domains must be a list")
 if not isinstance(data["estimates"],list):raise ValueError("estimates must be a list")
 for i,raw in enumerate(data["estimates"]):
  e=_obj(raw,f"estimates[{i}]");_str(e.get("market_key"),f"estimates[{i}].market_key");_enum(e.get("measure"),"measure",f"estimates[{i}].measure")
  _enum(e.get("calibration_status"),"calibration_status",f"estimates[{i}].calibration_status");_str(e.get("source_engine_version"),f"estimates[{i}].source_engine_version")
  if e["measure"]=="probability":
   outcomes=e.get("outcomes")
   if not isinstance(outcomes,list) or not outcomes:raise ValueError(f"estimates[{i}].outcomes must be non-empty")
   labels=set();values=[]
   for j,item in enumerate(outcomes):
    o=_obj(item,f"estimates[{i}].outcomes[{j}]");_str(o.get("label"),"outcome.label")
    if o["label"] in labels:raise ValueError("duplicate probability outcome")
    labels.add(o["label"]);v=_number(o.get("value"),"outcome.value")
    if not 0<=v<=1:raise ValueError("probability must be between 0 and 1")
    values.append(v)
   if e["market_key"]=="1x2" and (labels!={"home","draw","away"} or not math.isclose(sum(values),1,rel_tol=0,abs_tol=1e-6)):
    raise ValueError("1x2 requires home/draw/away probabilities summing to 1")
   if e.get("exhaustive") is True and not math.isclose(sum(values),1,rel_tol=0,abs_tol=1e-6):raise ValueError("exhaustive probabilities must sum to 1")
 if not isinstance(data["context"],list):raise ValueError("context must be a list")
 for i,factor in enumerate(data["context"]):
  f=_obj(factor,f"context[{i}]")
  if not isinstance(f.get("used_by_model"),bool):raise ValueError("context.used_by_model must be boolean")
  if not f["used_by_model"] and f.get("effect_method") is not None:raise ValueError("unused context cannot claim effect method")
 market=_obj(data["market"],"market");_enum(market.get("status"),"market_status","market.status")
 if market["status"]=="observed":
  _str(market.get("provider"),"market.provider");_time(market.get("fetched_at"),"market.fetched_at")
  count=market.get("bookmaker_count")
  if isinstance(count,bool) or not isinstance(count,int) or count<1:raise ValueError("observed market requires bookmaker_count >= 1")
 _obj(data["decision"],"decision");_obj(data["uncertainty"],"uncertainty")
 evaluation=_obj(data["evaluation"],"evaluation");_enum(evaluation.get("status"),"evaluation_status","evaluation.status")
 n=evaluation.get("sample_size")
 if n is not None and (isinstance(n,bool) or not isinstance(n,int) or n<0):raise ValueError("sample_size must be non-negative integer or null")
 if data["analysis_status"]=="available":
  if match["identity_status"]!="verified":raise ValueError("available requires verified identity")
  if not integrity:raise ValueError("available requires temporal integrity")
  if coverage["overall_status"]!="complete":raise ValueError("available requires complete coverage")
 if model["calibration_status"]=="validated":
  if evaluation["status"]!="evaluated_oos":raise ValueError("validated calibration requires evaluated_oos evidence")
  _str(evaluation.get("evaluation_version"),"evaluation.evaluation_version")
  if not isinstance(n,int) or isinstance(n,bool) or n<1:raise ValueError("validated calibration requires a positive OOS sample_size")
