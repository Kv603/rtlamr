import test from "node:test";
import assert from "node:assert/strict";
import {selectedSources, toggleSource, visibleSeries} from "../web/legend.js";

const sample = {
  live:[[0,30,0,"live"], [30,60,1,"held"]],
  ted:[[0,60,2,"ted"]],
  emporia:[[0,60,3,"emporia"]],
  averages:[[0,300,4,"confirmed"], [300,600,5,"provisional"], [600,900,6,"idm"]],
  missing:[[900,960]]
};
const plot = query => visibleSeries(sample, selectedSources(new URLSearchParams(query)));

test("a dashboard bookmark selects only the requested legend items", () => {
  const expected = {
    live:[[0,30,0,"live"]], ted:[[0,60,2,"ted"]], emporia:[], averages:[], missing:[]
  };
  assert.deepEqual(plot("?show=SCM+TED"), expected);
  assert.deepEqual(plot("?show=ted%2Bscm+unknown"), expected);
});

test("held readings, recovered intervals and gap shading have independent switches", () => {
  assert.deepEqual(plot("show=HELD+IDM+NODATA"), {
    live:[[30,60,1,"held"]], ted:[], emporia:[], averages:[[600,900,6,"idm"]], missing:[[900,960]]
  });
  assert.deepEqual(plot("show=AVERAGE+EMPORIA"), {
    live:[], ted:[], emporia:[[0,60,3,"emporia"]],
    averages:[[0,300,4,"confirmed"], [300,600,5,"provisional"]], missing:[]
  });
});

test("omitted, empty and unrecognized lists keep the normal graph", () => {
  for (const query of ["", "show=", "show=unknown"]) assert.deepEqual(plot(query), sample);
});

test("turning off the last item survives reload and the next toggle restores just that item", () => {
  const params = new URLSearchParams("view=overlay&duration=47&show=TED");
  toggleSource(params, "TED");
  assert.deepEqual(plot(params.toString()), {live:[], ted:[], emporia:[], averages:[], missing:[]});
  toggleSource(params, "SCM");
  toggleSource(params, "TED");
  assert.equal(params.toString(), "view=overlay&duration=47&show=SCM+TED");
});

test("a second click restores the default URL and all original readings", () => {
  const params = new URLSearchParams("duration=30");
  toggleSource(params, "IDM");
  assert.deepEqual(plot(params).averages, [[0,300,4,"confirmed"], [300,600,5,"provisional"]]);
  toggleSource(params, "IDM");
  assert.equal(params.toString(), "duration=30");
  assert.deepEqual(plot(params), sample);
});
