"""Private future native owner event/ack protocol; no ordinary IPC or activation.

The already admitted runtime remains the authority. A trusted native adapter
must prove its actual lifecycle/inhibitor and bind the same opaque identity
before it can construct this channel. No event here can admit a worker or
restore a grant. Parent lifetime stdin remains EOF-only, unchanged.
"""
import json
import re
from threading import get_ident

MAX_FRAME=1024
HEX=re.compile(r'[a-f0-9]{32}\Z')
WORKSPACE=re.compile(r'[a-f0-9]{1,16}:[a-f0-9]{1,16}\Z')
EVENT_FIELDS=frozenset({'version','workspace','incarnation','lease','epoch','sequence','event','nonce','previous'})


class Held(ValueError):pass


def require(ok):
    if not ok:raise Held('Local lifecycle event unavailable.')


def canonical(row):return json.dumps(row,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')


def parse(raw):
    require(type(raw)is bytes and 0<len(raw)<=MAX_FRAME)
    def unique(pairs):
        row={}
        for key,value in pairs:require(key not in row);row[key]=value
        return row
    try:row=json.loads(raw,object_pairs_hook=unique)
    except (UnicodeError,ValueError,RecursionError):raise Held('Local lifecycle event unavailable.') from None
    require(type(row)is dict and set(row)==EVENT_FIELDS and canonical(row)==raw and type(row['version'])is int and row['version']==1 and
            type(row['workspace'])is str and WORKSPACE.fullmatch(row['workspace']) and
            all(type(row[k])is str and HEX.fullmatch(row[k]) for k in ('incarnation','lease','nonce')) and
            all(type(row[k])is int and 1<=row[k]<2**53 for k in ('epoch','sequence')) and
            row['event'] in ('prepare_sleep','stop','release_confirmed','resume') and
            (row['previous'] is None or type(row['previous'])is str and HEX.fullmatch(row['previous'])))
    return row


class OwnerMetadataEvents:
    """Serialized owner-loop bridge, no public constructor on owner IPC.

    Exact repeated pending event is only a status poll, never the same
    transition twice. A terminal ack is replayable as an identical receipt
    until next sequence, and cannot confer active authority after cleanup.
    """
    def __init__(self,runtime,lifecycle,workspace,incarnation,lease,epoch):
        require(runtime.native_lifecycle_bound(lifecycle) and runtime.native_owner_binding_matches(workspace,incarnation))
        self.runtime=runtime;self.lifecycle=lifecycle;self.thread=get_ident()
        self.binding={'version':1,'workspace':workspace,'incarnation':incarnation,'lease':lease,'epoch':epoch}
        # Validate trusted internal identity with the same strict codec.
        parse(canonical({**self.binding,'sequence':1,'event':'stop','nonce':'0'*32,'previous':None}))
        self.phase='armed';self.sequence=0;self.last=None;self.reply=None;self.nonces=set()

    def _reply(self,row,state):
        # No scope ID, source bytes, path, timer, raw error, or provider fields.
        result={**row,'state':state}
        raw=canonical(result);require(len(raw)<=MAX_FRAME);return raw

    def _lose(self):
        # Terminal loss consumes all future admission. Never issue quiescence
        # from invalid wire, even if the actual worker later stops.
        self.runtime.stop('native_channel_lost');self.phase='lost';self.reply=None

    def event(self,raw):
        require(get_ident()==self.thread)
        try:
            require(self.phase!='lost');row=parse(raw)
            require(all(row[k]==v for k,v in self.binding.items()))
            if self.last is not None and raw==self.last:
                if self.reply is not None:return self.reply
                require(self.phase=='fenced')
                return self._poll(row)
            require(row['sequence']==self.sequence+1 and row['nonce'] not in self.nonces)
            self.sequence=row['sequence'];self.nonces.add(row['nonce']);self.last=raw;self.reply=None
            event=row['event']
            if self.phase=='armed':
                require(event in ('prepare_sleep','stop') and row['previous'] is None)
                if event=='prepare_sleep':self.runtime.preparing_sleep(self.lifecycle)
                else:self.runtime.stop('native_stop')
                self.phase='fenced';self.fence_event=event;self.fence_nonce=row['nonce']
                return self._poll(row)
            if self.phase=='quiescent':
                require(event=='release_confirmed' and row['previous']==self.fence_nonce)
                # Only the native side may send this after ACTUAL close of
                # the exact owned inhibitor. This method never closes a FD.
                require(self.runtime.inhibitor_released(self.lifecycle))
                self.release_nonce=row['nonce'];self.phase='released'
                self.reply=self._reply(row,'release_recorded');return self.reply
            if self.phase=='released':
                require(event=='resume' and self.fence_event=='prepare_sleep' and row['previous']==self.release_nonce)
                require(self.runtime.resume(self.lifecycle));self.phase='terminal'
                self.reply=self._reply(row,'review_required');return self.reply
            raise Held('Local lifecycle event unavailable.')
        except (Held,ValueError,TypeError,KeyError):
            self._lose();raise Held('Local lifecycle event unavailable.') from None

    def _poll(self,row):
        self.runtime.poll_terminal(self.lifecycle)
        self.runtime.retry_cleanup()
        if not self.runtime.inhibitor_releasable(self.lifecycle):return self._reply(row,'pending')
        self.phase='quiescent';self.reply=self._reply(row,'quiescent');return self.reply

    def closed(self):
        require(get_ident()==self.thread);self._lose()
