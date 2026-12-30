import datetime as dt
import pytest
from app.analysis_contract import validate_analysis_envelope
UTC=dt.timezone.utc
NOW=dt.datetime(2026,12,30,12,tzinfo=UTC)
def payload():
 return {"contract_version":"analysis.v1","analysis_id":"soc-123-v1","match":{"canonical_match_id":123,"provider_ids":[{"provider":"api_football","id":"456"}],"identity_status":"verified"},"sport":"SOC","analysis_status":"provisional","decision":{"status":"provisional","reason_codes":[]},"model":{"engine_family":"soccer_xg_poisson","engine_version":"v1","execution_mode":"shadow","calibration_status":"uncalibrated","calibration_version":None,"calibration_scope":None,"domain_status":"in_domain"},"temporal":{"feature_cutoff":NOW.isoformat(),"predicted_at":NOW.isoformat(),"kickoff_at":(NOW+dt.timedelta(hours=2)).isoformat(),"temporal_integrity":True},"coverage":{"overall_status":"partial","domains":[]},"estimates":[{"market_key":"1x2","measure":"probability","outcomes":[{"label":"home","value":.5},{"label":"draw","value":.25},{"label":"away","value":.25}],"exhaustive":True,"calibration_status":"uncalibrated","source_engine_version":"v1"}],"context":[],"market":{"status":"missing"},"uncertainty":{"method":"not_available","intervals":[]},"evaluation":{"status":"insufficient_oos","sample_size":0},"generated_at":NOW.isoformat()}
def test_valid_provisional_shadow():validate_analysis_envelope(payload())
def test_missing_field_rejected():
 p=payload();del p["coverage"]
 with pytest.raises(ValueError,match="coverage"):validate_analysis_envelope(p)
def test_naive_datetime_rejected():
 p=payload();p["generated_at"]="2026-12-30T12:00:00"
 with pytest.raises(ValueError,match="timezone-aware"):validate_analysis_envelope(p)
def test_available_requires_verified_identity():
 p=payload();p["analysis_status"]="available";p["match"]["identity_status"]="partial"
 with pytest.raises(ValueError,match="verified"):validate_analysis_envelope(p)
def test_available_requires_complete_coverage():
 p=payload();p["analysis_status"]="available"
 with pytest.raises(ValueError,match="complete"):validate_analysis_envelope(p)
def test_post_kickoff_prediction_rejected():
 p=payload();p["temporal"]["predicted_at"]=(NOW+dt.timedelta(hours=3)).isoformat()
 with pytest.raises(ValueError,match="ordering"):validate_analysis_envelope(p)
def test_abstention_can_report_temporal_failure():
 p=payload();p["analysis_status"]="abstained";p["temporal"]["temporal_integrity"]=False
 p["temporal"]["predicted_at"]=(NOW+dt.timedelta(hours=3)).isoformat();validate_analysis_envelope(p)
def test_1x2_probabilities_must_sum_to_one():
 p=payload();p["estimates"][0]["outcomes"][0]["value"]=.6
 with pytest.raises(ValueError,match="1x2"):validate_analysis_envelope(p)
def test_1x2_requires_three_outcomes():
 p=payload();p["estimates"][0]["outcomes"].pop()
 with pytest.raises(ValueError,match="1x2"):validate_analysis_envelope(p)
@pytest.mark.parametrize("value",[float("nan"),float("inf"),-.1,1.1,True])
def test_invalid_probability_rejected(value):
 p=payload();p["estimates"][0]["outcomes"][0]["value"]=value
 with pytest.raises(ValueError):validate_analysis_envelope(p)
def test_shadow_cannot_claim_validated_calibration():
 p=payload();p["model"]["calibration_status"]="validated";p["model"]["calibration_version"]="cal-v1";p["model"]["calibration_scope"]="SOC:1x2"
 with pytest.raises(ValueError,match="evaluated_oos"):validate_analysis_envelope(p)
def test_observed_market_requires_bookmaker_count():
 p=payload();p["market"]={"status":"observed","provider":"odds","fetched_at":NOW.isoformat(),"bookmaker_count":0}
 with pytest.raises(ValueError,match="bookmaker_count"):validate_analysis_envelope(p)
def test_unused_context_cannot_claim_effect():
 p=payload();p["context"]=[{"used_by_model":False,"effect_method":"manual"}]
 with pytest.raises(ValueError,match="effect method"):validate_analysis_envelope(p)
def test_nba_mean_is_not_converted_to_probability():
 p=payload();p["sport"]="NBA";p["estimates"]=[{"market_key":"points_margin","measure":"mean","outcomes":[{"label":"margin","value":4.2}],"calibration_status":"not_applicable","source_engine_version":"nba-v1"}]
 validate_analysis_envelope(p)
