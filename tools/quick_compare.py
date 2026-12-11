import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
"""Quick dev-seed sanity comparison (NOT the official benchmark; that is Step 4).
Usage: python tools/quick_compare.py normal,rush 1 2 3"""
import sys, time, numpy as np
from backend.config import *; from backend.events import generate_events
from backend.simulator import Simulation
from backend.controllers import ControlLoop
r=load_route()
def run(sc, mode, seed):
    c=load_config(scenario=sc, mode=mode, seed=seed, approval_mode='auto'); ev=generate_events(r,c)
    loop=ControlLoop(r,c); s=Simulation(r,c,ev,controller=loop).run()
    m=ev.arrival_s>=c.measure_start_s; w=(s.p_boarded-ev.arrival_s)[m]
    cvs=[]
    for i in range(r.n_stops):
        d=np.array(s.departures[i]); d=d[(d>=c.measure_start_s)&(d<c.measure_end_s)]; h=np.diff(d); cvs.append(h.std()/h.mean())
    return np.nanmean(w), np.nanpercentile(w,95), np.mean(cvs), s.denial_events, len(s.hold_log), s.hold_delay_pax_s
seeds=[int(x) for x in sys.argv[2:]] or [1,2,3]
for sc in sys.argv[1].split(','):
    for mode in ['fixed','headway','flowsync']:
        t0=time.time(); R=np.array([run(sc,mode,sd) for sd in seeds]); el=(time.time()-t0)/len(seeds)
        print(f'{sc:8s} {mode:9s} wait={R[:,0].mean():6.1f} p95={R[:,1].mean():5.0f} cv={R[:,2].mean():.3f} denials={R[:,3].mean():6.0f} holds={R[:,4].mean():5.0f} holddelay={R[:,5].mean():8.0f}  {el:.2f}s/run')
