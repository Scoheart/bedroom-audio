"""Resolve the stereo cluster primary before opening the audio session."""
import asyncio
import logging
from ipaddress import ip_address
import pyatv
from pyatv.conf import AppleTV,ManualService
from pyatv.const import Protocol,PairingRequirement
from pyatv.protocols.mrp import protobuf
from common import choose_leader,normalize

async def read_cluster(device):
    config=AppleTV(ip_address(device['address']),device['name'])
    config.add_service(ManualService(device['id'],Protocol.AirPlay,device['port'],
        dict(device['airplay']),pairing_requirement=PairingRequirement.NotNeeded))
    atv=None
    try:
        # AirPlay's remote-control-only session carries the HomePod's MRP info.
        atv=await pyatv.connect(config,asyncio.get_running_loop(),protocol=Protocol.AirPlay)
        # pyatv 0.18 exposes no cluster-primary API. Isolate this adapter to its
        # registered audio implementations rather than patching global callbacks.
        for audio in getattr(atv.audio,'instances',()):
            message=getattr(getattr(audio,'protocol',None),'device_info',None)
            if message is not None:
                info=protobuf.extract_inner(message)
                if info.clusterID and info.clusterLeaderID:
                    return {'cluster_id':info.clusterID,'cluster_leader_uid':info.clusterLeaderID}
        raise RuntimeError('音箱没有返回立体声主机信息')
    finally:
        if atv:
            tasks=atv.close()
            if tasks:await asyncio.gather(*tasks,return_exceptions=True)

async def resolve_receiver(devices, preferred=None):
    records=[dict(device) for device in devices]
    online=[device for device in records if device.get('reachable')]
    if len(online)==1:
        # Each member receives its own stream. An absent cluster primary must
        # not prevent the remaining physical receiver from playing.
        target=online[0]
        logging.getLogger('BedroomAudio').info('available_receiver id=%s address=%s',
            target['id'],target['address'])
        return target,{'source':'available-member' if target.get('pair_id') else 'single-receiver'}
    initial=choose_leader(records, preferred)
    pair=initial.get('pair_id')
    if not pair:return initial,{'source':'single-receiver'}
    candidates=[initial]+[d for d in records if d['id']!=initial['id']
        and d.get('reachable') and d.get('pair_id')==pair]
    errors=[]
    for candidate in candidates:
        try:
            info=await asyncio.wait_for(read_cluster(candidate),5)
            if info['cluster_id']!=pair:raise RuntimeError('音箱返回的立体声组与发现结果不一致')
            candidate.update(info)
            # `initial` may be a separate reference supplied by the caller.
            for record in records:
                if record['id']==candidate['id']:record.update(info)
            primary=choose_leader(records, preferred)
            if normalize(primary.get('airplay',{}).get('psi',''))!=normalize(info['cluster_leader_uid']):
                raise RuntimeError('未能匹配立体声主机身份')
            route={'source':'stereo-cluster-primary',**info,'queried_id':candidate['id']}
            logging.getLogger('BedroomAudio').info('cluster_route queried=%s primary=%s address=%s cluster=%s',
                candidate['id'],primary['id'],primary['address'],pair)
            return primary,route
        except Exception as error:
            errors.append(str(error) or type(error).__name__)
            for record in records:
                record.pop('cluster_id',None);record.pop('cluster_leader_uid',None)
    raise RuntimeError('无法确认立体声主机，请刷新设备后重试：'+'；'.join(errors))


def stream_targets(devices,target):
    """Open streams only for reachable members of the selected stereo pair."""
    if not target.get('reachable'):
        raise RuntimeError('所选音箱暂时无法连接，请刷新设备后重试。')
    return [target]+[device for device in devices
        if device['id']!=target['id'] and device.get('reachable')
        and device.get('pair_id') and device['pair_id']==target.get('pair_id')]
