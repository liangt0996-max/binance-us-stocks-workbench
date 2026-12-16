"""单文件B因子：BTC滚动24h涨超阈值，持有市值最小一档，重复触发顺延。

参数：(BTC涨幅阈值, 有效小时, 最小市值比例)，默认(0.05,72,0.20)。
放入factors，按配套config运行原backtest.py，不改core、不运行准备脚本。
直接读取config.pre_data_path及data_source_dict['coin-cap'][1]的现有数据。
首次自动建立压缩缓存；行情/市值文件、日期或本因子代码变化时自动换缓存。
缓存不包含账户收益或未来成交价，只有历史BTC涨幅、交易映射及D-2市值排名。
hold_period须为1H；72小时由因子控制。市值按币数取floor(N*比例)。
"""
from pathlib import Path
from collections import defaultdict
from functools import lru_cache
import gc
import hashlib
import json
import os
import time
import numpy as np
import pandas as pd

_HOUR = 3_600_000_000_000
_VERSION = 1


@lru_cache(maxsize=1)
def _settings():
    import config
    price = Path(config.pre_data_path).expanduser().resolve()
    cap_cfg = getattr(config, 'data_source_dict', {}).get('coin-cap')
    cap = Path(cap_cfg[1] if cap_cfg and len(cap_cfg)>1 else price.parent/'coin-cap').expanduser().resolve()
    start, end = pd.Timestamp(config.start_date), pd.Timestamp(config.end_date)
    if start != start.floor('h') or end != end.floor('h') or start >= end:
        raise ValueError('回测起止时间需为完整小时，结束时间大于开始时间')
    files = [price/f'{k}_dict.pkl' for k in ['spot','swap']]
    files += [price/f'market_pivot_{k}.pkl' for k in ['spot','swap']]
    if not all(p.is_file() for p in files):
        raise FileNotFoundError('pre_data_path缺少原B的spot/swap_dict或market_pivot文件')
    cap_files = sorted(cap.glob('*.csv'))
    if not cap_files:
        raise FileNotFoundError('市值目录无CSV文件：'+str(cap))
    fingerprint = [(str(p),p.stat().st_size,p.stat().st_mtime_ns) for p in files+cap_files]
    code_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    key = hashlib.sha256(json.dumps([_VERSION,code_hash,str(start),str(end),fingerprint],ensure_ascii=False).encode()).hexdigest()[:24]
    cache_dir = Path(config.__file__).resolve().parent/'data'/'BtcRollingSmallCapAuto'
    cache_dir.mkdir(parents=True,exist_ok=True)
    return price,cap,start,end,cache_dir/f'{key}.npz'


def _build(price, cap_dir, start, end):
    hours = pd.date_range(start,end-pd.Timedelta(hours=1),freq='h')
    history = pd.date_range(start-pd.Timedelta(hours=24),hours[-1],freq='h')
    days = pd.date_range(start.normalize(),end.normalize(),freq='D')
    cap_days = days-pd.Timedelta(days=2)
    print('[BtcRollingSmallCap] 首次读取现有行情/市值，自动准备公共输入...',flush=True)
    # 按原研究的预处理元数据合并现货与合约，不依赖外置映射CSV。
    spot = {k:v for k,v in pd.read_pickle(price/'spot_dict.pkl').items() if k.endswith('-USDT')}
    swap = {k:v for k,v in pd.read_pickle(price/'swap_dict.pkl').items() if k.endswith('-USDT')}
    groups = defaultdict(lambda: {'spot':[],'swap':[]})
    for symbol in spot: groups[symbol]['spot'].append(symbol)
    for symbol,bars in swap.items():
        linked = bars['symbol_spot'].iloc[-1]
        canonical = linked if isinstance(linked,str) and linked and linked in spot else symbol
        groups[canonical]['swap'].append(symbol)
    for group in groups.values():
        group['swap'].sort(key=lambda s:swap[s]['first_candle_time'].iloc[-1])
    caps = {}
    for name in sorted(groups):
        path = cap_dir/f'{name}.csv'
        if not path.is_file(): continue
        try:
            f = pd.read_csv(path,skiprows=1,encoding='gbk',usecols=['candle_begin_time','circulating_mcap'])
            f['candle_begin_time'] = pd.to_datetime(f['candle_begin_time'],errors='coerce')
            f = f.dropna(subset=['candle_begin_time']).drop_duplicates('candle_begin_time',keep='last').set_index('candle_begin_time')
            caps[name] = pd.to_numeric(f.circulating_mcap,errors='coerce').reindex(cap_days).to_numpy(float)
        except (ValueError,UnicodeError):
            continue  # 无法匹配有效历史市值的币不参与当日排名
    if not caps: raise ValueError('行情币种无法匹配有效circulating_mcap数据')
    names = sorted(caps); lookup={name:i for i,name in enumerate(names)}
    cap = np.column_stack([caps[n] for n in names]);del caps
    source = np.full((len(hours),len(names)),-1,dtype=np.int16)
    previous = np.zeros((len(days),len(names)),bool)
    instruments=[];btc_return=None
    for kind,is_spot in [('spot',1),('swap',0)]:
        raw=spot if is_spot else swap
        candidates=sorted({s for n in names for s in groups[n][kind]})
        owners={s:lookup[n] for n in names for s in groups[n][kind]}
        allowed={};ids={}
        for symbol in candidates:
            iid=len(instruments);ids[symbol]=iid
            instruments.append([int(is_spot),symbol,iid,owners[symbol]])
            f=raw[symbol].drop_duplicates('candle_begin_time',keep='last').set_index('candle_begin_time').reindex(history)
            p=f.close.to_numpy(float)
            valid=f['是否交易'].eq(1).to_numpy() & np.isfinite(p) & (p>0)
            ok=valid[24:].copy()
            if is_spot:
                both=f.symbol_spot.astype(object).fillna('').ne('') & f.symbol_swap.astype(object).fillna('').ne('')
                ok &= ~both.to_numpy()[24:]
            allowed[symbol]=ok
            if kind=='swap' and symbol=='BTC-USDT':
                bad=np.r_[0,np.cumsum(~valid)]
                complete=(bad[25:]-bad[:-25])==0
                btc_return=np.full(len(hours),np.nan)
                btc_return[complete]=p[24:][complete]/p[:-24][complete]-1
        for name in names:
            for symbol in groups[name][kind]:
                source[allowed[symbol],lookup[name]]=ids[symbol]
        raw_keys=set(raw)
        if is_spot: del spot
        else: del swap
        del raw,allowed;gc.collect()
        pivot=pd.read_pickle(price/f'market_pivot_{kind}.pkl')
        if pivot['close'].index.max()<hours[-1]: raise ValueError(kind+'价格未覆盖回测结束时间')
        close=pivot['close'].reindex(index=days-pd.Timedelta(hours=1))
        for name in names:
            for symbol in groups[name][kind]:
                if symbol in raw_keys and symbol in close.columns:
                    p=close[symbol].to_numpy(float)
                    previous[:,lookup[name]] |= np.isfinite(p)&(p>0)
        del pivot,close;gc.collect()
    if btc_return is None or not np.isfinite(btc_return).all():
        raise ValueError('BTC缺少连续完整24h数据或回测开始前24h预热数据')
    if len(instruments)>=np.iinfo(np.int16).max: raise ValueError('交易对数量超出支持范围')
    rank=np.zeros(cap.shape,dtype=np.int16);counts=np.zeros(len(days),np.int16)
    for i in range(len(days)):
        valid=np.flatnonzero(np.isfinite(cap[i]) & (cap[i]>0) & previous[i])
        order=valid[np.argsort(-cap[i,valid],kind='stable')]
        counts[i]=len(order);rank[i,order]=np.arange(1,len(order)+1)
    if not (counts>0).all(): raise ValueError('部分日期没有足够的历史市值/前日末价格，请检查市值日期覆盖')
    meta={'version':_VERSION,'start_ns':int(start.value),'start':str(start),'end_exclusive':str(end),
          'instruments':instruments,'canonical_names':names,'hours':len(hours),'cap_lag_days':2,
          'mapping':'原始预处理数据symbol_spot与first_candle_time；现货合约同币归并',
          'initial_condition':'只使用开始前24h价格预热，不携带开始前的触发'}
    result={'source_id':source,'rank_desc':rank,'eligible_count':counts,'btc_return_24h':btc_return,
            'day_index':days.get_indexer((hours+pd.Timedelta(hours=1)).normalize()).astype(np.int16),
            'meta_json':np.array(json.dumps(meta,ensure_ascii=False))}
    print('[BtcRollingSmallCap] 自动输入完成：',len(names),'个市值币种，',len(hours),'小时',flush=True)
    return result


@lru_cache(maxsize=1)
def _context():
    price,cap,start,end,path=_settings()
    lock=path.with_suffix('.lock');owned=False
    if not path.exists():
        waited=time.monotonic()
        while not path.exists():
            try:
                fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
                os.write(fd,str(os.getpid()).encode());os.close(fd);owned=True
                break
            except FileExistsError:
                if time.monotonic()-waited>900:
                    raise TimeoutError('等待公共缓存超过15分钟。若上次进程已异常结束，请删除锁文件重试：'+str(lock))
                time.sleep(.5)
        if owned:
            temp=path.with_name(path.stem+f'.{os.getpid()}.tmp')
            try:
                if not path.exists():
                    arrays=_build(price,cap,start,end)
                    with temp.open('wb') as f:np.savez_compressed(f,**arrays)
                    del arrays;gc.collect()
                    os.replace(temp,path)
            finally:
                if temp.exists():temp.unlink()
                lock.unlink(missing_ok=True)
    with np.load(path,allow_pickle=False) as z:
        arrays={key:z[key] for key in z.files}
    meta=json.loads(str(arrays.pop('meta_json')))
    if meta['version']!=_VERSION: raise ValueError('自动缓存版本不一致，请删除本因子缓存后重试')
    arrays['meta']=meta
    arrays['lookup']={(int(spot),symbol):(int(iid),int(coin)) for spot,symbol,iid,coin in meta['instruments']}
    return arrays


def universe():
    """可放在config底部：white_list=universe()；在主进程自动准备一次输入。"""
    return sorted({s for _,s in _context()['lookup']})


def _param(param):
    if not isinstance(param,(tuple,list)) or len(param)!=3:
        raise ValueError('参数用(阈值,持续小时,市值比例)，例如(0.05,72,0.20)')
    threshold,hold,fraction=float(param[0]),int(param[1]),float(param[2])
    if not np.isfinite(threshold) or hold!=param[1] or hold<1 or not 0<fraction<=1:
        raise ValueError('阈值必须有限，小时数为正整数，比例在(0,1]')
    return threshold,hold,fraction


@lru_cache(maxsize=32)
def _gate(threshold,hold):
    returns=_context()['btc_return_24h']
    hit=np.isfinite(returns)&(returns>threshold)
    ix=np.arange(len(hit),dtype=np.int64)
    latest=np.maximum.accumulate(np.where(hit,ix,-10**12))
    return ix-latest<hold


def _values(df,param):
    threshold,hold,fraction=_param(param)
    out=np.zeros(len(df),np.int8)
    if df.empty:return out
    symbols=df.symbol.dropna().astype(str).unique();markets=df.is_spot.dropna().unique()
    if len(symbols)!=1 or len(markets)!=1:raise ValueError('只接受单一交易对、单一市场数据')
    ctx=_context();pair=ctx['lookup'].get((int(markets[0]),symbols[0]))
    if pair is None:return out
    ns=pd.DatetimeIndex(pd.to_datetime(df.candle_begin_time)).as_unit('ns').asi8
    delta=ns-int(ctx['meta']['start_ns']);h=delta//_HOUR
    valid=(delta%_HOUR==0)&(h>=0)&(h<len(ctx['btc_return_24h']))
    rows=np.flatnonzero(valid);h=h[rows];iid,coin=pair
    day=ctx['day_index'][h];rank=ctx['rank_desc'][day,coin];count=ctx['eligible_count'][day]
    bottom=np.floor(count.astype(float)*fraction+1e-12).astype(np.int64)
    small=(rank>count-bottom)&(rank>0)
    tradeable=ctx['source_id'][h,coin]==iid
    out[rows]=(_gate(threshold,hold)[h]&small&tradeable).astype(np.int8)
    return out


def signal(*args):
    df,param,factor_name=args[:3]
    df[factor_name]=_values(df,param)
    return df


def signal_multi_params(df,param_list):
    return {str(p):pd.Series(_values(df,p),index=df.index) for p in param_list}
