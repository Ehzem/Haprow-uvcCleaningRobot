function result = uvc_dose_simulation(overrides)
% UVC_DOSE_SIMULATION Coverage planning and direct UV-C surface dose.
% Save this file on the MATLAB path, then run:
%   result = uvc_dose_simulation;
%   result = uvc_dose_simulation(struct('targetDose',100,'makePlots',false));
% No specialist toolboxes. MATLAB R2016b or newer (implicit expansion).
% Units: geometry m; time s; power W; irradiance W/m^2 internally;
% dose mJ/cm^2 externally. 1 J/m^2 = 0.1 mJ/cm^2.
% This predicts direct radiation, NOT microbial inactivation or certification.
% Original uploaded files are unchanged. See README for assumptions/references.
if nargin < 1, overrides = struct; end
cfg = defaults();
names = fieldnames(overrides);
for k = 1:numel(names)
    assert(isfield(cfg,names{k}), 'Unknown configuration field: %s',names{k});
    cfg.(names{k}) = overrides.(names{k});
end
validateConfig(cfg);
selfChecks();
if ~exist(cfg.outputDir,'dir'), mkdir(cfg.outputDir); end

% Furniture adapted from the original 0.5 m map, not a surveyed OT.
% [xmin xmax ymin ymax zmin zmax], world y increases upward.
if isempty(cfg.boxes)
    boxes = [3.00 5.00 2.50 3.50 0 0.85; ... % operating table
             1.50 2.50 2.00 3.00 0 1.20; ... % anaesthesia equipment
             4.00 5.50 1.00 1.50 0 0.90; ... % instrument table
             1.00 2.00 4.50 5.00 0 0.90; ... % supply cart
             6.00 6.50 1.50 2.00 0 1.40; ... % equipment stand
             5.50 6.00 4.00 4.50 0 1.40];
else
    boxes = cfg.boxes;
end
assert(size(boxes,2)==6 && all(boxes(:,2)>boxes(:,1)) && ...
    all(boxes(:,4)>boxes(:,3)) && all(boxes(:,6)>boxes(:,5)), 'Invalid boxes');
assert(all(boxes(:,1)>=0 & boxes(:,2)<=cfg.room(1) & ...
    boxes(:,3)>=0 & boxes(:,4)<=cfg.room(2) & ...
    boxes(:,5)>=0 & boxes(:,6)<=cfg.room(3)), 'Furniture outside room');

[xg,yg,nav] = navigationMap(cfg,boxes);
startCost = (xg-cfg.startXY(1)).^2+(yg-cfg.startXY(2)).^2+1e8*(~nav);
[~,startIndex] = min(startCost(:));
assert(any(nav(:)),'No collision-free robot positions');
[sr,sc] = ind2sub(size(nav),startIndex);
reachable = flood(nav,sr,sc);
nav = nav & reachable;
[P,N,A,G] = surfaceSamples(cfg,boxes);
fprintf('Room %.2f x %.2f m; %.2f m/s; %d surface patches (%.2f m^2).\n', ...
    cfg.room(1),cfg.room(2),cfg.speed,size(P,1),sum(A));
fprintf('UV-C power: %.2f W/lamp x 4, output factor %.3f. Target %.1f mJ/cm^2.\n', ...
    cfg.lampPower,cfg.outputFactor,cfg.targetDose);

% Raster sweep waypoints, connected by orientation-state Dijkstra paths.
% This is alternating grid coverage, not formal cell decomposition.
[pathRC,laneRC] = sweepRoute(nav,[sr sc],cfg);
pathXY = [xg(sub2ind(size(nav),pathRC(:,1),pathRC(:,2))), ...
          yg(sub2ind(size(nav),pathRC(:,1),pathRC(:,2)))];
assert(all(nav(sub2ind(size(nav),pathRC(:,1),pathRC(:,2)))));
assert(all(sum(abs(diff(pathRC)),2)==1),'Nonadjacent route steps');

D = zeros(size(P,1),1);
pose = [pathXY(1,:) 0]; elapsed = 0; distance = 0; turns = 0;
trace = zeros(0,6); % [time x y heading speed doseCoveragePercent]
fprintf('Integrating initial sweep (%d grid steps)...\n',size(pathXY,1)-1);
[D,pose,elapsed,distance,turns,trace] = executeRoute( ...
    D,pose,elapsed,distance,turns,trace,pathXY,P,N,A,boxes,cfg);
baselineDose = D;
baselineTime = elapsed;
baselineDistance = distance;
baselineTurns = turns;
baselineTrace = trace;

% Candidate poses are reachable grid positions; precompute irradiance.
% Greedy correction adds a pose, the actual transit dose, and a finite dwell.
visiblyReachable = [];
stops = zeros(0,6); % x y yaw dwell_s cumulativeTime_s coveragePercent
if cfg.enableCorrection
    [cr,cc] = find(nav);
    take = mod(cr-1,cfg.candidateStride)==0 & mod(cc-1,cfg.candidateStride)==0;
    candidates = [xg(sub2ind(size(nav),cr(take),cc(take))), ...
                  yg(sub2ind(size(nav),cr(take),cc(take)))];
    candidatePoses = zeros(0,3);
    for yaw = cfg.candidateYaw
        candidatePoses = [candidatePoses; candidates repmat(yaw,size(candidates,1),1)]; %#ok<AGROW>
    end
    assert(~isempty(candidatePoses),'No candidate positions; reduce candidateStride');
    fprintf('Evaluating %d exposure poses...\n',size(candidatePoses,1));
    rates = zeros(size(P,1),size(candidatePoses,1));
    for k = 1:size(candidatePoses,1)
        rates(:,k) = 0.1*irradiance(P,N,candidatePoses(k,:),boxes,cfg);
    end
    visiblyReachable = any(rates>cfg.minRate,2);
    for iteration = 1:cfg.maxStops
        if weightedCoverage(D,A,cfg.targetDose)>=cfg.goalCoverage, break; end
        deficit = max(0,cfg.targetDose-D);
        remaining = cfg.maxExtraTime-(elapsed-baselineTime);
        if remaining<=0, break; end
        probe = min(cfg.probeDwell,remaining);
        gain = sum(A.*min(deficit,rates*probe),1)/cfg.targetDose;
        travelEstimate = hypot(candidatePoses(:,1)-pose(1),candidatePoses(:,2)-pose(2))/cfg.speed;
        score = gain'./(probe+travelEstimate+cfg.turn90Time);
        [bestScore,chosen] = max(score);
        if bestScore<=1e-12, break; end
        target = candidatePoses(chosen,:);
        targetCost = (xg-target(1)).^2+(yg-target(2)).^2;
        [~,cidx] = min(targetCost(:));
        [tr,tc] = ind2sub(size(nav),cidx);
        poseCost = (xg-pose(1)).^2+(yg-pose(2)).^2;
        [~,pidx] = min(poseCost(:));
        [pr,pc] = ind2sub(size(nav),pidx);
        h = nearestHeading(pose(3));
        rc = shortestRoute(nav,[pr pc],[tr tc],h,cfg);
        xy = [xg(sub2ind(size(nav),rc(:,1),rc(:,2))), ...
              yg(sub2ind(size(nav),rc(:,1),rc(:,2)))];
        % Skip a candidate if actual travel plus final rotation exceeds budget.
        travelBudget = routeDuration(xy,pose(3),cfg) + ...
            abs(wrapAngle(target(3)-endHeading(xy,pose(3))))*cfg.turn90Time/(pi/2);
        if travelBudget>=remaining
            rates(:,chosen)=0; continue;
        end
        [D,pose,elapsed,distance,turns,trace] = executeRoute( ...
            D,pose,elapsed,distance,turns,trace,xy,P,N,A,boxes,cfg);
        [D,pose,elapsed,turns,trace] = rotateTo(D,pose,target(3),elapsed,turns,trace,P,N,A,boxes,cfg);
        rate = 0.1*irradiance(P,N,pose,boxes,cfg);
        deficit = max(0,cfg.targetDose-D);
        useful = deficit>1e-8 & rate>cfg.minRate;
        if ~any(useful), rates(:,chosen)=0; continue; end
        required = max(deficit(useful)./rate(useful));
        remaining = cfg.maxExtraTime-(elapsed-baselineTime);
        dwell = max(0,min([required,cfg.maxDwell,remaining]));
        D = D+rate*dwell;
        elapsed = elapsed+dwell;
        trace(end+1,:) = [elapsed pose 0 100*weightedCoverage(D,A,cfg.targetDose)]; %#ok<AGROW>
        stops(end+1,:) = [pose dwell elapsed 100*weightedCoverage(D,A,cfg.targetDose)]; %#ok<AGROW>
        fprintf('  Stop %d: %.1f s dwell; area meeting target %.1f%%\n', ...
            size(stops,1),dwell,100*weightedCoverage(D,A,cfg.targetDose));
    end
end

metrics = metricTable(baselineDose,D,A,G,cfg);
scenario = {'Initial sweep';'Sweep plus correction'};
mission = table(scenario,[baselineTime;elapsed]/60, ...
    [baselineDistance;distance],[baselineTurns;turns], ...
    [100*weightedCoverage(baselineDose,A,cfg.targetDose);100*weightedCoverage(D,A,cfg.targetDose)], ...
    'VariableNames',{'Scenario','Time_min','Distance_m','RotationEvents','SurfaceDoseCoverage_pct'});
disp(mission); disp(metrics);
result = struct('cfg',cfg,'boxes',boxes,'surfaceXYZ',P,'surfaceNormals',N, ...
    'surfaceArea',A,'surfaceGroup',G,'baselineDose',baselineDose,'finalDose',D, ...
    'pathXY',pathXY,'laneRC',laneRC,'trace',trace,'baselineTrace',baselineTrace, ...
    'stops',stops,'metrics',metrics,'mission',mission,'reachableNav',nav, ...
    'candidateVisible',visiblyReachable);
assert(all(D>=baselineDose-1e-10),'Correction decreased dose');
assert(all(isfinite(D)) && all(D>=0),'Invalid dose');
assert(isempty(trace) || all(diff(trace(:,1))>0),'Time must increase');
save(fullfile(cfg.outputDir,'uvc_results.mat'),'result');
writetable(mission,fullfile(cfg.outputDir,'mission_summary.csv'));
writetable(metrics,fullfile(cfg.outputDir,'surface_metrics.csv'));
writetable(array2table([P N A G baselineDose D], ...
    'VariableNames',{'x_m','y_m','z_m','nx','ny','nz','area_m2','group', ...
    'baseline_mJ_cm2','final_mJ_cm2'}),fullfile(cfg.outputDir,'surface_dose.csv'));
writetable(array2table(trace,'VariableNames', ...
    {'time_s','x_m','y_m','heading_rad','speed_m_s','doseCoverage_pct'}), ...
    fullfile(cfg.outputDir,'trajectory.csv'));
if cfg.makePlots, plotResults(result,xg,yg); end
fprintf('Results written to %s\n',cfg.outputDir);
end

function c = defaults()
c.room = [8 6 2.8]; % [x y z] m; retain original nominal 6 x 8 m, not 400 ft^2
c.navResolution = 0.25;
c.surfaceSpacing = 0.30; % patch areas are exact for rectangular faces
c.laneSpacing = 0.50; % trial value, NOT a validated disinfection width
c.speed = 0.1;
c.acceleration = 0.6; % assumed; not measured
c.turn90Time = 3; % assumed stop-and-rotate time; 180 deg takes twice this
c.dt = 1; % maximum integration interval; midpoint quadrature
c.maxTurnStep = pi/12;
c.startXY = [0.75 0.75];
c.robotLength = 0.50; c.robotWidth = 0.40; % CAD target footprint
c.clearance = 0.05; % assumed additional navigation clearance
c.baseHeight = 0.40; % ASSUMED; CAD image has no height dimension
c.mastWidth = 0.06; % ASSUMED opaque central square mast
c.lampOffset = 0.12; % ASSUMED lamp centre radius, four cardinal positions
c.lampBottom = 0.50; % ASSUMED height above floor
c.lampLength = 0.85; % ASSUMED emitting length, not overall pin-to-pin length
c.lampSegments = 12;
c.lampPower = 12.3; % W UV-C per tube at 100 h; Philips 928039504005
c.outputFactor = 1; % try 0.85 for manufacturer lifetime-depreciation scenario
c.targetDose = 20; % mJ/cm^2, literature comparison scenario, NOT validated OT target
c.boxes = []; % override with Nx6 [xmin xmax ymin ymax zmin zmax]
c.enableCorrection = true;
c.candidateStride = 2; c.candidateYaw = [0 pi/2];
c.goalCoverage = 0.95; % engineering stopping objective, not a clinical standard
c.maxStops = 12; c.maxExtraTime = 1800; c.maxDwell = 180;
c.probeDwell = 60; c.minRate = 1e-8;
c.makePlots = true;
c.outputDir = fullfile(pwd,'uvc_dose_results');
end

function validateConfig(c)
assert(numel(c.room)==3 && all(c.room>0));
positive = {'navResolution','surfaceSpacing','laneSpacing','speed','acceleration', ...
    'turn90Time','dt','maxTurnStep','robotLength','robotWidth','baseHeight', ...
    'mastWidth','lampOffset','lampLength','lampPower','targetDose','probeDwell','minRate'};
for k=1:numel(positive), assert(isscalar(c.(positive{k})) && isfinite(c.(positive{k})) && c.(positive{k})>0,positive{k}); end
assert(c.lampSegments>=1 && mod(c.lampSegments,1)==0);
assert(c.candidateStride>=1 && mod(c.candidateStride,1)==0);
assert(c.outputFactor>0 && c.outputFactor<=1);
assert(c.goalCoverage>0 && c.goalCoverage<=1);
assert(c.clearance>=0 && c.maxStops>=0 && c.maxExtraTime>=0 && c.maxDwell>=0);
assert(c.lampBottom>c.baseHeight && c.lampBottom+c.lampLength<c.room(3));
assert(c.lampOffset>c.mastWidth/2,'Lamps must lie outside opaque mast');
assert(abs(c.laneSpacing/c.navResolution-round(c.laneSpacing/c.navResolution))<1e-8, ...
    'laneSpacing must be an integer multiple of navResolution');
end

function [X,Y,nav] = navigationMap(c,B)
x = c.navResolution/2:c.navResolution:c.room(1);
y = c.navResolution/2:c.navResolution:c.room(2);
[X,Y] = meshgrid(x,y);
r = hypot(c.robotLength/2,c.robotWidth/2)+c.clearance;
nav = X>=r & X<=c.room(1)-r & Y>=r & Y<=c.room(2)-r;
for k=1:size(B,1)
    dx=max(max(B(k,1)-X,0),X-B(k,2));
    dy=max(max(B(k,3)-Y,0),Y-B(k,4));
    nav = nav & hypot(dx,dy)>r;
end
end

function seen = flood(nav,r,c)
seen=false(size(nav)); q=zeros(numel(nav),2); q(1,:)=[r c]; seen(r,c)=true;
head=1; tail=1; dirs=[0 1;1 0;0 -1;-1 0];
while head<=tail
    u=q(head,:); head=head+1;
    for h=1:4
        v=u+dirs(h,:);
        if inside(v,nav) && nav(v(1),v(2)) && ~seen(v(1),v(2))
            seen(v(1),v(2))=true; tail=tail+1; q(tail,:)=v;
        end
    end
end
end

function [path,goals] = sweepRoute(nav,start,cfg)
rows=find(any(nav,2)); stride=round(cfg.laneSpacing/cfg.navResolution);
chosen=rows(1):stride:rows(end);
if chosen(end)~=rows(end), chosen(end+1)=rows(end); end
path=start; goals=zeros(0,2); h=1;
for k=1:numel(chosen)
    r=chosen(k); cs=find(nav(r,:));
    if mod(k,2)==0, cs=fliplr(cs); end
    for col=cs
        target=[r col]; goals(end+1,:)=target; %#ok<AGROW>
        [part,h]=shortestRoute(nav,path(end,:),target,h,cfg);
        path=[path;part(2:end,:)]; %#ok<AGROW>
    end
end
end

function [path,lastH] = shortestRoute(nav,start,goal,startH,cfg)
% Heading-state Dijkstra, decrease-key via a dense frontier (no duplicates).
[R,C]=size(nav); costs=inf(R,C,4); done=false(R,C,4); parent=zeros(R,C,4);
sidx=sub2ind([R C 4],start(1),start(2),startH); costs(sidx)=0;
dirs=[0 1;1 0;0 -1;-1 0]; target=0;
while true
    open=costs; open(done)=inf; [best,u]=min(open(:));
    if ~isfinite(best), break; end
    [r,c,h]=ind2sub([R C 4],u);
    if isequal([r c],goal), target=u; break; end
    done(u)=true;
    for nh=1:4
        v=[r c]+dirs(nh,:);
        if ~inside(v,nav) || ~nav(v(1),v(2)), continue; end
        vi=sub2ind([R C 4],v(1),v(2),nh);
        turns=min(mod(nh-h,4),mod(h-nh,4));
        candidate=best+cfg.navResolution/cfg.speed+turns*cfg.turn90Time;
        if candidate<costs(vi), costs(vi)=candidate; parent(vi)=u; end
    end
end
assert(target~=0,'No route to requested waypoint');
chain=target;
while chain(end)~=sidx, chain(end+1)=parent(chain(end)); end %#ok<AGROW>
chain=fliplr(chain); [r,c,h]=ind2sub([R C 4],chain);
path=[r(:) c(:)]; lastH=h(end);
end

function yes = inside(v,nav)
yes=all(v>=1) && v(1)<=size(nav,1) && v(2)<=size(nav,2);
end

function [P,N,A,G] = surfaceSamples(c,B)
% Nonoverlapping midpoint patches on floor, room walls, furniture tops/sides.
P=zeros(0,3); N=P; A=zeros(0,1); G=A;
[P,N,A,G]=addFace(P,N,A,G,3,0,[0 c.room(1)],[0 c.room(2)],[0 0 1],1,c.surfaceSpacing);
keep=true(size(A));
for k=1:size(B,1)
    keep=keep & ~(P(:,1)>B(k,1) & P(:,1)<B(k,2) & P(:,2)>B(k,3) & P(:,2)<B(k,4));
end
P=P(keep,:);N=N(keep,:);A=A(keep);G=G(keep);
[P,N,A,G]=addFace(P,N,A,G,1,0,[0 c.room(2)],[0 c.room(3)],[1 0 0],2,c.surfaceSpacing);
[P,N,A,G]=addFace(P,N,A,G,1,c.room(1),[0 c.room(2)],[0 c.room(3)],[-1 0 0],2,c.surfaceSpacing);
[P,N,A,G]=addFace(P,N,A,G,2,0,[0 c.room(1)],[0 c.room(3)],[0 1 0],2,c.surfaceSpacing);
[P,N,A,G]=addFace(P,N,A,G,2,c.room(2),[0 c.room(1)],[0 c.room(3)],[0 -1 0],2,c.surfaceSpacing);
for k=1:size(B,1)
    b=B(k,:); group=k+2;
    [P,N,A,G]=addFace(P,N,A,G,3,b(6),b(1:2),b(3:4),[0 0 1],group,c.surfaceSpacing);
    [P,N,A,G]=addFace(P,N,A,G,1,b(1),b(3:4),b(5:6),[-1 0 0],group,c.surfaceSpacing);
    [P,N,A,G]=addFace(P,N,A,G,1,b(2),b(3:4),b(5:6),[1 0 0],group,c.surfaceSpacing);
    [P,N,A,G]=addFace(P,N,A,G,2,b(3),b(1:2),b(5:6),[0 -1 0],group,c.surfaceSpacing);
    [P,N,A,G]=addFace(P,N,A,G,2,b(4),b(1:2),b(5:6),[0 1 0],group,c.surfaceSpacing);
end
% Reject patches buried strictly inside another box (when custom boxes overlap).
keep=true(size(A));
for k=1:size(B,1)
    b=B(k,:); keep=keep & ~(P(:,1)>b(1)+1e-8 & P(:,1)<b(2)-1e-8 & ...
        P(:,2)>b(3)+1e-8 & P(:,2)<b(4)-1e-8 & P(:,3)>b(5)+1e-8 & P(:,3)<b(6)-1e-8);
end
P=P(keep,:);N=N(keep,:);A=A(keep);G=G(keep);
end

function [P,N,A,G] = addFace(P,N,A,G,axisIndex,fixed,ur,vr,normal,group,spacing)
nu=ceil(diff(ur)/spacing); nv=ceil(diff(vr)/spacing);
u=ur(1)+((1:nu)-0.5)*diff(ur)/nu;
v=vr(1)+((1:nv)-0.5)*diff(vr)/nv;
[U,V]=meshgrid(u,v); Q=zeros(numel(U),3); axes=setdiff(1:3,axisIndex);
Q(:,axisIndex)=fixed; Q(:,axes(1))=U(:); Q(:,axes(2))=V(:);
P=[P;Q];N=[N;repmat(normal,size(Q,1),1)];
A=[A;repmat(diff(ur)*diff(vr)/(nu*nv),size(Q,1),1)];
G=[G;repmat(group,size(Q,1),1)];
end

function E = irradiance(P,N,pose,B,c)
% Uniform isotropic point segments approximate each finite tube.
% dE = (Phi_segment/(4*pi*r^2))*max(0,n dot direction_to_source).
% Ray tests include furniture, opaque base and mast. No reflections.
yaw=pose(3); rot=[cos(yaw) -sin(yaw);sin(yaw) cos(yaw)];
localXY=c.lampOffset*[1 0;0 1;-1 0;0 -1];
z=c.lampBottom+((1:c.lampSegments)-0.5)*c.lampLength/c.lampSegments;
E=zeros(size(P,1),1);
PL=P; PL(:,1:2)=(P(:,1:2)-pose(1:2))*rot;
robotBoxes=[-c.robotLength/2 c.robotLength/2 -c.robotWidth/2 c.robotWidth/2 0 c.baseHeight; ...
    -c.mastWidth/2 c.mastWidth/2 -c.mastWidth/2 c.mastWidth/2 c.baseHeight c.lampBottom+c.lampLength];
phi=c.lampPower*c.outputFactor/c.lampSegments;
for j=1:4
    xy=localXY(j,:)*rot'+pose(1:2);
    for iz=1:numel(z)
        S=[xy z(iz)]; d=S-P; r2=max(sum(d.^2,2),realmin);
        cosine=max(0,sum(N.*d,2)./sqrt(r2));
        visible=cosine>0;
        for k=1:size(B,1), visible=visible & ~rayBox(S,P,B(k,:)); end
        SL=[localXY(j,:) z(iz)];
        for k=1:2, visible=visible & ~rayBox(SL,PL,robotBoxes(k,:)); end
        E=E+visible.*phi.*cosine./(4*pi*r2);
    end
end
end

function blocked = rayBox(S,P,b)
% Exact segment / axis-aligned box slab intersection. End-point contact is
% excluded so a target on its own box face does not shadow itself.
lo=zeros(size(P,1),1); hi=ones(size(P,1),1); valid=true(size(lo));
d=P-S;
for ax=1:3
    lower=b(2*ax-1); upper=b(2*ax);
    parallel=abs(d(:,ax))<1e-12;
    valid=valid & ~(parallel & (S(ax)<lower || S(ax)>upper));
    denom=d(:,ax); denom(parallel)=1;
    a=(lower-S(ax))./denom; z=(upper-S(ax))./denom;
    near=min(a,z); far=max(a,z); near(parallel)=-inf; far(parallel)=inf;
    lo=max(lo,near); hi=min(hi,far);
end
blocked=valid & hi>lo+1e-10 & hi>1e-7 & lo<1-1e-7;
end

function [D,pose,t,dist,turns,trace] = executeRoute(D,pose,t,dist,turns,trace,xy,P,N,A,B,c)
i=1;
while i<size(xy,1)
    delta=xy(i+1,:)-xy(i,:); direction=delta/norm(delta); j=i+1;
    while j<size(xy,1)
        d=xy(j+1,:)-xy(j,:);
        if norm(d/norm(d)-direction)>1e-8, break; end
        j=j+1;
    end
    yaw=atan2(direction(2),direction(1));
    [D,pose,t,turns,trace]=rotateTo(D,pose,yaw,t,turns,trace,P,N,A,B,c);
    L=norm(xy(j,:)-xy(i,:)); [T,ta,vp]=motionParameters(L,c);
    steps=max(1,ceil(T/c.dt)); h=T/steps; origin=xy(i,:);
    for q=1:steps
        mid=(q-0.5)*h; [s,v]=motionAt(mid,L,T,ta,vp,c.acceleration);
        sample=[origin+s*direction yaw];
        D=D+0.1*irradiance(P,N,sample,B,c)*h;
        % Trace position is at end of interval, dose integrates at midpoint.
        [se,ve]=motionAt(q*h,L,T,ta,vp,c.acceleration);
        trace(end+1,:)=[t+q*h origin+se*direction yaw ve 100*weightedCoverage(D,A,c.targetDose)]; %#ok<AGROW>
    end
    t=t+T; dist=dist+L; pose=[xy(j,:) yaw]; i=j;
end
end

function [D,pose,t,turns,trace] = rotateTo(D,pose,yaw,t,turns,trace,P,N,A,B,c)
angle=wrapAngle(yaw-pose(3));
if abs(angle)<1e-10, pose(3)=yaw; return; end
T=abs(angle)*c.turn90Time/(pi/2);
steps=max([1 ceil(T/c.dt) ceil(abs(angle)/c.maxTurnStep)]); h=T/steps;
for k=1:steps
    sample=[pose(1:2) pose(3)+angle*(k-0.5)/steps];
    D=D+0.1*irradiance(P,N,sample,B,c)*h;
    trace(end+1,:)=[t+k*h pose(1:2) pose(3)+angle*k/steps 0 100*weightedCoverage(D,A,c.targetDose)]; %#ok<AGROW>
end
t=t+T; turns=turns+1; pose(3)=yaw;
end

function [T,ta,vp] = motionParameters(L,c)
vp=min(c.speed,sqrt(c.acceleration*L)); ta=vp/c.acceleration;
T=L/vp+ta;
end

function [s,v] = motionAt(t,L,T,ta,vp,a)
if t<ta, s=0.5*a*t*t; v=a*t;
elseif t<=T-ta, s=0.5*a*ta^2+vp*(t-ta); v=vp;
else, rem=max(0,T-t); s=L-0.5*a*rem^2; v=a*rem;
end
end

function T = routeDuration(xy,yaw,c)
T=0;i=1;
while i<size(xy,1)
    d=xy(i+1,:)-xy(i,:); u=d/norm(d); j=i+1;
    while j<size(xy,1)
        d=xy(j+1,:)-xy(j,:); if norm(d/norm(d)-u)>1e-8,break;end
        j=j+1;
    end
    nextYaw=atan2(u(2),u(1));
    T=T+abs(wrapAngle(nextYaw-yaw))*c.turn90Time/(pi/2)+motionParameters(norm(xy(j,:)-xy(i,:)),c);
    yaw=nextYaw;i=j;
end
end

function yaw = endHeading(xy,fallback)
yaw=fallback;
if size(xy,1)>1,d=xy(end,:)-xy(end-1,:);yaw=atan2(d(2),d(1));end
end
function h = nearestHeading(yaw)
h=mod(round(yaw/(pi/2)),4)+1;
end
function angle = wrapAngle(angle)
angle=mod(angle+pi,2*pi)-pi;
end
function cov = weightedCoverage(D,A,target)
cov=sum(A(D>=target*(1-1e-9)))/sum(A);
end

function tbl = metricTable(B,D,A,G,c)
labels={'All sampled surfaces';'Floor';'Walls';'Operating table'; ...
    'Anaesthesia equipment';'Instrument table';'Supply cart';'Stand 1';'Stand 2'};
ids=[0 1 2 3 4 5 6 7 8]; n=numel(ids);
area=zeros(n,1); before=area; after=area; minDose=area; meanDose=area;
for i=1:n
    mask=G==ids(i);if ids(i)==0,mask=true(size(G));end
    area(i)=sum(A(mask));
    if area(i)==0,before(i)=NaN;after(i)=NaN;minDose(i)=NaN;meanDose(i)=NaN;continue;end
    before(i)=100*weightedCoverage(B(mask),A(mask),c.targetDose);
    after(i)=100*weightedCoverage(D(mask),A(mask),c.targetDose);
    minDose(i)=min(D(mask));meanDose(i)=sum(D(mask).*A(mask))/area(i);
end
tbl=table(labels,area,before,after,minDose,meanDose,'VariableNames', ...
    {'Surface','Area_m2','BaselineCoverage_pct','FinalCoverage_pct','MinimumDose_mJ_cm2','MeanDose_mJ_cm2'});
end

function plotResults(r,X,Y)
c=r.cfg;
f=figure('Color','w','Name','UV-C predicted dose');
subplot(2,2,1); hold on;
for k=1:size(r.boxes,1)
    b=r.boxes(k,:);rectangle('Position',[b(1) b(3) b(2)-b(1) b(4)-b(3)],'FaceColor',[.8 .8 .8]);
end
plot(r.pathXY(:,1),r.pathXY(:,2),'b-');
if ~isempty(r.stops),scatter(r.stops(:,1),r.stops(:,2),35,'r','filled');end
axis equal; xlim([0 c.room(1)]);ylim([0 c.room(2)]);grid on;
xlabel('x (m)');ylabel('y (m)');title('Sweep path; red = correction stops');
for panel=2:3
    subplot(2,2,panel);
    if panel==2,d=r.baselineDose;name='Initial sweep';else,d=r.finalDose;name='With correction';end
    scatter3(r.surfaceXYZ(:,1),r.surfaceXYZ(:,2),r.surfaceXYZ(:,3),10,min(d/c.targetDose,1.5),'filled');
    axis equal;view(40,30);caxis([0 1.5]);colorbar;grid on;
    xlabel('x (m)');ylabel('y (m)');zlabel('z (m)');
    title(sprintf('%s: dose / target (1 = met)',name));
end
subplot(2,2,4); plot(r.trace(:,1)/60,r.trace(:,6),'LineWidth',1.5);grid on;
xlabel('Elapsed time (min)');ylabel('Surface area meeting dose (%)');ylim([0 100]);
title('Area-weighted predicted dose coverage');
colormap(parula);
saveas(f,fullfile(c.outputDir,'dose_comparison.png'));
f=figure('Color','w','Name','Navigation and exposure');
subplot(1,2,1);imagesc(X(1,:),Y(:,1),r.reachableNav);set(gca,'YDir','normal');
axis equal tight;hold on;plot(r.pathXY(:,1),r.pathXY(:,2),'r-');title('Reachable robot-centre space');
xlabel('x (m)');ylabel('y (m)');
subplot(1,2,2);bar([r.metrics.BaselineCoverage_pct(2:end) r.metrics.FinalCoverage_pct(2:end)]);
set(gca,'XTick',1:height(r.metrics)-1,'XTickLabel',r.metrics.Surface(2:end),'XTickLabelRotation',45);
ylabel('Area meeting dose (%)');ylim([0 100]);legend('Sweep','With correction','Location','best');grid on;
saveas(f,fullfile(c.outputDir,'coverage_by_surface.png'));
end

function selfChecks()
% Geometry regressions, endpoint exclusion, normal orientation and motion.
b=[0 1 0 1 0 1];
assert(rayBox([-1 .5 .5],[2 .5 .5],b),'Ray should be blocked');
assert(~rayBox([-1 2 .5],[2 2 .5],b),'Ray should miss box');
assert(~rayBox([-1 .5 .5],[0 .5 .5],b),'Visible target face should not self-shadow');
assert(rayBox([-1 .5 .5],[1 .5 .5],b),'Far face should be shadowed');
assert(~rayBox([2 .5 .5],[2 .5 2],b),'Parallel outside ray should miss');
c=defaults();[T,ta,vp]=motionParameters(1,c);[s,v]=motionAt(T,1,T,ta,vp,c.acceleration);
assert(abs(s-1)<1e-12 && abs(v)<1e-12);
% Isotropic source check: 12.3 W at 1 m, normal incidence for 10 s.
assert(abs(0.1*(12.3/(4*pi))*10-0.9788029)<1e-6);
assert(nearestHeading(pi/2)==2 && nearestHeading(-pi/2)==4);
end
