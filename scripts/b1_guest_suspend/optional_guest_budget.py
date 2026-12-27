"""Pure same-job reservation planner; no acquisition, launch or authorization."""
import re
import sys

JOB=64*60
RESERVE=255
GUI_MIN=720
PACKAGE_MIN=600
PACKAGE_MAX=840
PREP_MIN=120
PREP_MAX=180
TRANSITION=15


def plan(start,now,outcome):
    if not (type(start)is int and type(now)is int and 0<=start<=now and outcome in ('success','failure')):
        return 'held',0
    remaining=JOB-(now-start)-RESERVE
    if outcome=='failure':
        # Existing admitted sole-AX diagnostic; GUI is ineligible.
        return ('packaged',min(PACKAGE_MAX,remaining)) if remaining>=PACKAGE_MIN else ('held',0)
    available=remaining-GUI_MIN-TRANSITION
    if available>=PACKAGE_MIN:return 'packaged',min(PACKAGE_MAX,available)
    if available>=PREP_MIN:return 'prerequisites',min(PREP_MAX,available)
    return 'held',0


if __name__=='__main__':
    if len(sys.argv)!=4 or not all(re.fullmatch(r'[0-9]{1,18}',x) for x in sys.argv[1:3]):
        print('held 0')
    else:
        print(*plan(int(sys.argv[1]),int(sys.argv[2]),sys.argv[3]))
