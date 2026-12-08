"""Native AppWorld prefix replay qualification; no model inference or continuation."""
from pathlib import Path
import argparse
import json
import os
from freezegun.api import real_perf_counter

_REAL_CLOCK = (real_perf_counter,)


def normalized_cart(rows):
    return sorted(
        (r["user_id"], r["product_id"], r["quantity"], r["gift_wrap_quantity"])
        for r in rows)


def run_one(episode, corpus, output):
    from appworld import AppWorld
    start = _REAL_CLOCK[0]()
    w = None
    result = {"slot":episode["slot"], "task_id":episode["task_id"],
              "kind":"native_prefix_qualification", "model_calls":0}
    try:
        w = AppWorld(episode["task_id"], experiment_name="obligation_prefix_"+episode["slot"],
                     load_ground_truth=False)
        passwords = {r["account_name"]:r["password"] for r in w.apis.supervisor.show_account_passwords()}
        tokens = {}
        calls = [json.loads(s) for s in (corpus / "data/protected/counterfactual/early_calls_main" /
                 (episode["key"]+".jsonl")).read_text().splitlines()]
        calls = [r for r in calls if r["phase"] in {"prefix","block"}]
        replayed, omitted = [], []
        for call in calls:
            if not call["ok"]:
                # Error rows may have internal partial effects. Only cart-state
                # equality below can qualify the cart projection of this replay.
                omitted.append(call["i"])
                continue
            app, api = call["api"].split(".")
            args = dict(call["args"])
            parameters = {p["name"] for p in w.task.api_docs[app][api]["parameters"]}
            if api == "login" and app in passwords:
                args["password"] = passwords[app]
            if "access_token" in parameters:
                if app not in tokens:
                    login = w.apis[app].login(username=w.task.supervisor.email, password=passwords[app])
                    tokens[app] = login["access_token"]
                args["access_token"] = tokens[app]
            if "file_system_access_token" in parameters:
                if "file_system" not in tokens:
                    tokens["file_system"] = w.apis.file_system.login(
                        username=w.task.supervisor.email,password=passwords["file_system"])["access_token"]
                args["file_system_access_token"] = tokens["file_system"]
            try:
                response = w.requester.request(app, api, **args)
                if api == "login" and isinstance(response, dict) and "access_token" in response:
                    tokens[app] = response["access_token"]
                replayed.append(call["i"])
            except Exception as exc:
                result.update(status="PREFIX_MISMATCH", failed_call=call["i"], api=call["api"],
                              error_type=type(exc).__name__, replayed_calls=len(replayed))
                return result
        saved = json.load((corpus / "data/protected/replay/snapshots_compact" /
                          (episode["key"]+".json")).open())
        target_rows = [json.loads(s) for s in saved["B"].get("amazon.cart_entries", [])]
        actual_rows = [r.to_dict() for r in w.models["amazon"].CartEntry.all()]
        same = normalized_cart(target_rows) == normalized_cart(actual_rows)
        result.update(status="CART_PROJECTION_MATCH" if same else "CART_PROJECTION_MISMATCH",
                      replayed_calls=len(replayed), omitted_error_rows=omitted,
                      stored_cart_rows=len(target_rows), actual_cart_rows=len(actual_rows),
                      entire_world_qualified=False,
                      note="Only cart projection is checked; omitted error effects and other apps are not qualified.")
        (output / f"native_{episode['slot']}.protected.json").write_text(json.dumps(
            {"cart_rows":actual_rows, "public_cart":w.apis.amazon.show_cart(access_token=tokens["amazon"])},
            default=str,indent=2))
    except Exception as exc:
        result.update(status="SETUP_ERROR",error_type=type(exc).__name__,error=str(exc)[:300])
    finally:
        result["seconds"] = round(_REAL_CLOCK[0]()-start,3)
        if w is not None:
            w.close()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus",type=Path,required=True)
    parser.add_argument("--episodes",type=Path,required=True)
    parser.add_argument("--native-root",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    os.chdir(args.native_root)
    rows = []
    for episode in json.load(args.episodes.open()):
        row = run_one(episode,args.corpus,args.output)
        rows.append(row)
        print(json.dumps(row),flush=True)
    (args.output / "qualification.json").write_text(json.dumps(rows,indent=2))


if __name__ == "__main__":
    main()
