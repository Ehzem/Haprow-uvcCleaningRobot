UV-C BOT: MATLAB DOSE SIMULATION, FIRST IMPLEMENTATION

RUN
1. Extract the ZIP into a new folder (leave your original MATLAB files unchanged).
2. Open MATLAB, set Current Folder to the extracted folder, and run:
       result = uvc_dose_simulation;
   No Robotics, Navigation or other specialist toolbox is required.
   Requires MATLAB R2016b or newer. This is a function file: do not run sections.
3. Figures appear and a folder named uvc_dose_results contains:
   - uvc_results.mat: configuration, geometry, path, trace, dose and metrics.
   - mission_summary.csv: before/after time, distance and surface dose coverage.
   - surface_metrics.csv: area-weighted results for each surface group.
   - surface_dose.csv: patch positions, normals, area, before/after dose.
   - trajectory.csv: interval-end time, position, yaw, speed and dose coverage.
   - dose_comparison.png and coverage_by_surface.png.
   Candidate evaluation and irradiation integration may take several minutes.
   Final MATLAB tables and figures are the results to return for review.

WHAT IS IMPLEMENTED
- A raster sweep inspired by your alternating horizontal sweep; Dijkstra over
  position and heading connects its waypoints without crossing obstacles.
- Conservative circular navigation clearance enclosing the 500 x 400 mm base
  at every heading, plus 50 mm assumed margin. This may reject narrow gaps
  that a fully orientation-aware rectangular footprint could negotiate.
- Metric 8 m (x) x 6 m (y) x 2.8 m (z) room. The outer walls are boundaries,
  not extra 0.5 m thick blocked cells. This removes the scale ambiguity in
  the original file. The original room's nominal 6 x 8 m is retained; it is
  48 m^2, NOT the separate 400 ft^2 example (37.16 m^2).
- Fixed furniture footprints adapted from your original 0.5 m grid; random
  clutter omitted so the first model is reproducible and interpretable.
  Furniture positions are shifted into metric coordinates, not a measured OT.
- Four vertical lamps, each approximated by equally powered isotropic segments.
- Direct ray/box visibility for furniture and the robot's opaque base/mast.
- Lambert cosine RECEIVING-surface factor; lamp emission itself is approximated
  as isotropic point segments. This is NOT a calibrated cylindrical-lamp
  angular-emission model. It is a finite-line approximation.
- Uniform midpoint-sampled rectangular surface patches, weighted by their areas.
  Evaluated surfaces: exposed floor, four room walls, and furniture tops/sides.
  Ceiling, undersides and the robot's own surfaces are excluded from targets.
- Lamp power remains on throughout travel, rotation and stationary exposure.
- Exact analytical straight-segment acceleration/cruise/deceleration timing;
  stop and rotate at each corner. Straight motion integrated at time midpoints.
- Greedy extra exposure poses: benefit in area-weighted dose deficit divided
  by estimated travel plus dwell time. Actual transit path and its dose are
  then integrated. This is a heuristic, NOT proof of an optimal route.
- Actual additional mission time is capped, including transit and rotation.
  Reaching the time/stop limit can leave surfaces below the dose target.

MODEL EQUATIONS AND UNITS
For surface point i and lamp segment j:
  E_ij = V_ij * Phi_j/(4*pi*r_ij^2) * max(0, n_i dot u_ij)  [W/m^2]
  D_i(k+1) = D_i(k) + 0.1 * sum_j(E_ij) * delta_t          [mJ/cm^2]
  Phi_j = lampPower * outputFactor / lampSegments.
V is 0 or 1 from direct visibility; u points from target toward source.
1 W/m^2 = 0.1 mW/cm^2. 1 J/m^2 = 0.1 mJ/cm^2.
No arbitrary dose multiplier, clipped-distance floor or fixed UV radius is used.
Dose colour plots cap their displayed ratio at 1.5; saved numeric doses are NOT
capped. A ratio of 1 means the selected dose target was reached in the model.

DESIGN INPUTS AND UNCONFIRMED ASSUMPTIONS
Confirmed by current conversation/CAD:
- 0.1 m/s disinfection travel speed.
- 500 x 400 mm base target; 160 mm wheels; 35 kg design mass.
  Wheel diameter/mass are not needed for this prescribed-trajectory radiation
  calculation. This file does not simulate motor torque, current or batteries.
- Four Philips TUV 30 W lamps, confirmed by user.
Manufacturer design basis:
- Philips TUV 30W 1SL/25-Latest, order code 928039504005.
- 12.3 W UV-C per lamp at 100 operating hours; 253.7 nm.
- 30 W electrical per lamp, 102 V operating voltage. Electrical total 120 W,
  emitted UV-C total 49.2 W; ballast losses are separate electrical loads.
- Maximum overall length including pins 908.8 mm. This is NOT emitting length.
Assumptions to edit in defaults() near the beginning of the MATLAB file:
- lampLength = 0.85 m emitting length (not obtained from CAD/datasheet).
- lampBottom = 0.50 m above floor.
- lampOffset = 0.12 m radial offset; centres at +x,+y,-x,-y of robot.
- baseHeight = 0.40 m; mastWidth = 0.06 m (opaque square central mast).
- Furniture heights: table .85 m, anaesthesia unit 1.20 m, instrument table
  .90 m, supply cart .90 m, stands 1.40 m.
- Furniture is modelled as solid opaque boxes: a table blocks light below its
  whole footprint, unlike a real table with legs. Replace with constituent
  boxes when actual geometry is known; adjust metric labels accordingly.
- acceleration = 0.6 m/s^2; turn90Time = 3 s; clearance = 0.05 m.
- laneSpacing = 0.50 m is a trial spacing, NOT established dose coverage width.
- targetDose = 20 mJ/cm^2 is a literature comparison scenario, NOT a validated
  clinical disinfection target. Compare 100 mJ/cm^2 as a second scenario.
- goalCoverage = 95% is an engineering stopping setting, NOT a clinical standard.
- maxExtraTime = 1800 s, maxStops = 12, maxDwell = 180 s per stop.

EXAMPLES
Run only the initial route:
  r = uvc_dose_simulation(struct('enableCorrection',false));
Compare higher dose in a separate output folder:
  r100 = uvc_dose_simulation(struct('targetDose',100, ...
      'outputDir',fullfile(pwd,'dose_100')));
Run a lamp-ageing scenario (manufacturer's 15% lifetime depreciation):
  aged = uvc_dose_simulation(struct('outputFactor',0.85, ...
      'outputDir',fullfile(pwd,'dose_aged')));
Change assumed lamp mounting dimensions:
  r = uvc_dose_simulation(struct('lampBottom',0.45,'lampOffset',0.14));
Disable figures for batch runs:
  r = uvc_dose_simulation(struct('makePlots',false));

ACCURACY CHECKS TO RUN IN MATLAB
1. Repeat the same configuration with dt = 0.5 instead of 1.0 seconds.
2. Repeat with lampSegments = 24 instead of 12.
3. Repeat with surfaceSpacing = 0.15 instead of 0.30 m.
4. Compare mean dose, critical-surface minimum dose, area meeting dose and
   total time. A target-threshold percentage can change sharply even when
   underlying dose changes little. Keep the trajectory fixed (disableCorrection)
   for clean quadrature/convergence comparisons; greedy choices can otherwise
   change between runs.
5. Change laneSpacing in multiples of navResolution (e.g. 0.25,0.50,0.75 m).
   Compare DOSE coverage, mission time and critical surfaces, not visited cells.
6. To assess correction-candidate density, reduce candidateStride from 2 to 1.
   result.candidateVisible indicates illumination possible from the SAMPLED
   candidate poses only. False does NOT prove physical inaccessibility.
7. Once hardware is available, measure UV-C irradiance at several positions
   and heights, then calibrate the source/occlusion model. Reflectors, holders,
   lamp temperature, ballast operation, dirt and ageing affect delivered power.
   The uncalibrated model is not guaranteed to over- or under-predict reality.

KNOWN LIMITS
No measured irradiance calibration, reflected/scattered light, detailed CAD
mesh, lamp holder geometry, sensor errors, dynamic obstacles, controller tracking
error, wheel slip, lamp warmup or biological survival model. Robot rotation has
constant assumed angular speed, without angular acceleration dynamics.
All sampled room walls are included in the target denominator, even when high
or difficult to illuminate; low coverage must remain visible in the results.
Local geometric tests run automatically. MATLAB is unavailable in the authoring
environment: the full .m file has not been executed here. Independent numerical
checks and MATLAB syntax parsing are reported in validation_notes.txt.

REFERENCES
1. Official Philips/Signify product page, UV-C output and electrical values:
https://www.signify.com/global/prof/special-lamps/uv-c-disinfection/air/philips-tuv-t8/928039504005_EU/product
Official alternative datasheet:
https://www.signify.com/api/assets/v1/file/Signify/content/928039504005_EU.en_AU.PROF.FP/TUV_30W_1SL_25_Latest.pdf
2. Mantelli et al., Autonomous Environment Disinfection Based on Dynamic UV-C
   Irradiation Map, IEEE RA-L 7(2), 2022. DOI: 10.1109/LRA.2022.3152719.
   Basis: accumulated dose, occlusion, segmented lamps, dose-aware planning;
   20/100 mJ/cm^2 comparison scenarios and maximum speed 0.1 m/s.
   This implementation is not a reproduction of their planner.
3. Fueszl et al., The use of a UV-C disinfection robot in the routine
   cleaning process: a field study in an Academic hospital, 2021.
   DOI: 10.1186/s13756-021-00945-4. Reported mobile disinfection speed 0.1 m/s.
