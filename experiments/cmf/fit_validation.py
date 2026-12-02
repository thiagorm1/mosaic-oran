"""Additional event-state checks for calibrated recovery models."""
import csv
from pathlib import Path


def validate_recovery(directory: Path):
    state={};recoveries=0
    with (directory/'events.csv').open() as stream:
        for event in csv.DictReader(stream):
            user=event['user'];kind=event['event']
            if kind=='call_attempt':state[user]='attempt'
            elif kind=='call_admitted':
                if state.get(user)!='attempt':raise ValueError('Admission without call attempt')
                state[user]='connected'
            elif kind=='call_blockage':
                if state.get(user)!='attempt':raise ValueError('Blockage without call attempt')
                state[user]='blocked'
            elif kind=='radio_link_failure':
                if state.get(user)!='connected':raise ValueError('RLF without a connected call')
                state[user]='dropped'
            elif kind=='connection_recovered':
                if state.get(user)!='dropped':raise ValueError('Recovery without preceding RLF in this call')
                state[user]='connected';recoveries+=1
            elif kind=='call_ended':state[user]='ended'
            elif kind=='handover' and state.get(user)!='connected':
                raise ValueError('Handover without a connected call')
    return {'event_state_invariants':'passed','recoveries':recoveries}
