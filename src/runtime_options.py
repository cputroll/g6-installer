"""G6's editable surface for the pinned runtimes. Values are runtime tokens, not UI labels."""
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Option:
    group: str
    store: str
    key: str
    label: str
    values: tuple
    default: str
    hint: str
    kind: str = ''


RESOLUTIONS = '3840x2160|2560x1440|1920x1080|1664x936|1280x720'
CLASSIC = dict(move_up='W', move_down='S', move_left='A', move_right='D', walk='G', sprint='SPACE',
               jump='MOUSE3, B', crouch='SHIFT', reload='CTRL', enter_vehicle='F, E', interact='none',
               weapon_wheel='TAB', cover='Q', look_behind='C', focus='CAPSLOCK', confirm='ENTER',
               cancel='BACKSPACE', view='V, M', menu='ESC', pause='P', map='none', dpad_up='UP, T',
               dpad_down='DOWN', dpad_left='LEFT', dpad_right='RIGHT', aim_key='Z', shoot_key='X',
               handbrake='SPACE', right_stick_mouse='ALT', horn='G', radio_wheel='Q', headlights='H',
               left_stick_drag='MOUSE4', right_stick_drag='MOUSE5', flight_throttle_up='NUMADD',
               flight_throttle_down='NUMSUBTRACT', flight_yaw_left='Q, NUM7', flight_yaw_right='E, NUM9',
               flight_pitch_down='W, NUM8', flight_pitch_up='S, NUM5', flight_roll_left='A, NUM4',
               flight_roll_right='D, NUM6', flight_fire='SPACE, NUM0', flight_gear='G')
ALIASES = dict(move_up='moveup', move_down='movedown', move_left='moveleft', move_right='moveright',
               sprint='a', jump='x melee', reload='b', enter_vehicle='y', weapon_wheel='lb', cover='rb',
               crouch='ls', look_behind='rs', menu='start', view='back select', dpad_up='dpadup',
               dpad_down='dpaddown', dpad_left='dpadleft', dpad_right='dpadright', shoot_key='rt',
               aim_key='lt', right_stick_mouse='rightstickmouse')
ALIASES.update({k:k.replace('_','') for k in CLASSIC if k.startswith('flight_')})


@lru_cache(maxsize=2)
def options(name):
    larp = name == 'larp'
    rows = []
    group = 'Display'
    def add(store, key, label, values='', default=None, hint='', kind=''):
        choices = tuple(values.split('|')) if values else ()
        rows.append(Option(group, store, key, label, choices,
                           default if default is not None else choices[0], hint, kind))
    p, m, c, b, e = 'picture', 'menu', 'controls', 'bindings', 'env'
    add(m if larp else 'launcher', 'console', 'Console profile', 'series-s|series-x',
        'series-s' if larp else 'series-x', 'Series S targets 1080p; Series X targets 4K. Applies at launch.')
    if larp: add(m, 'display_mode', 'Display mode', 'windowed|borderless')
    add(p if larp else 'options', 'resolution', 'Resolution', 'default|'+RESOLUTIONS+('|3440x1440|5120x1440' if larp else ''),
        hint='Ultrawide resolutions are experimental (title 1.0.2.1).' if larp else '')
    add(p if larp else 'options', 'frame_rate', 'Frame-rate cap', ('default|' if larp else '')+'30|40|60','60')
    add(p, 'sync_interval', 'Sync interval', 'default|1|2|3|4')
    add(p, 'gamma', 'Gamma', 'default|'+'|'.join(map(str, range(31))))
    if larp:
        add(p,'exposure','Exposure (EV)','default|-2.0|-1.5|-1.0|-0.75|-0.5|-0.25|0.0|+0.25|+0.5|+0.75|+1.0|+1.5|+2.0')
        add(m,'stretch','Stretch to window','0|1')
        add(e,'LARP_HDR','HDR10 output','default|0|1',hint='Requires Windows HDR.')
        add(e,'LARP_HDR_MAX_NITS','HDR peak brightness (nits)',default='default',kind='int:200:10000')
        add(e,'LARP_HDR_PAPER_WHITE','HDR paper white (nits)',default='default',kind='int:80:500')
        add(e,'LARP_DARK_TITLE','Dark title bar','default|1|0')
    group = 'Performance'
    add(p,'upscaler','Upscaler','default|off|dlss|fsr'+('|dittosr' if larp else ''))
    add(p,'upscaler_mode','Upscaler quality','default|native|ultra quality|quality|balanced|performance|ultra performance')
    add(p,'frame_generation','Frame generation','default|off|2x|3x|4x|5x|6x',hint='Requires an active upscaler. Available multipliers depend on the generator and GPU.')
    add(p,'frame_generator','Frame generator','default|dlss|fsr'+('|mvfg|ditto' if larp else ''))
    add(p,'reflex','NVIDIA Reflex','default|off|on|boost')
    add(p,'upscaler_sharpening','Sharpening','default|off|0.1|0.2|0.3|0.4|0.5|0.6|0.7|0.8|0.9|1')
    add(p,'texture_detail','Texture detail','default|full|1 level down|2 levels down')
    add(p,'scaling_mode','Title render scale','default|1/1|1/2|2/3|3/4|4/5|5/6|7/8|9/10|11/12|14/15|29/30')
    add(p,'taa','Title TAA','default|0|1|2')
    add(p,'motion_blur','Motion blur','default|off|on')
    add(p,'motion_blur_limit','Motion blur limit','default|4|8|12|16|24|32')
    add(p,'motion_blur_scale','Motion blur scale','default|0.25|0.5|0.75|1|1.5|2')
    if larp:
        add(m,'fg_backend','Frame generation backend','ngx|streamline',hint='Streamline requires its optional runtime libraries.')
        add('preset','graphics_preset','Performance preset','restore|performance',hint='Backs up quality and texture detail before applying; Restore uses that backup.')
    group = 'Controller'
    if larp:
        add(m,'controls','Input mode','auto|mnk|pad')
        add(m,'prompts','Button prompts','auto|xbox|playstation|keys')
        add(m,'ds_triggers','Adaptive triggers','auto|1|0')
        add(e,'LARP_DS_LIGHTBAR','DualSense lightbar',default='default',kind='color',hint='Enter #RRGGBB, red, amber, magenta, white, off, or default.')
        add(e,'LARP_DS_TRIGGER_RUMBLE','Trigger rumble style','default|wall')
        add(c,'profile','Controls profile','modern|classic|custom',hint='Choosing a preset replaces the key bindings. Custom keeps them.')
    else:
        add('launcher','cnf_input','Keyboard layout','bindings|fixed',hint='Use bindings.ini or the fixed keyboard table. Neither choice removes your saved bindings.')
    add(c if larp else b,'sensitivity' if larp else 'Sensitivity','Mouse sensitivity',default='1' if larp else '0.135',kind='float:0.2:5' if larp else 'positive')
    add(c if larp else b,'invert_y' if larp else 'InvertY','Invert mouse Y','0|1')
    add(e if larp else b,'LARP_MOUSE_CAMERA' if larp else 'NativeAim','Direct mouse camera', 'default|direct|stick' if larp else '1|0')
    add(e if larp else b,'LARP_MOUSE_CAMERA_SENS' if larp else 'AimSensitivity','Camera sensitivity (rad/count)',default='default' if larp else '0.0015',kind='float:0.00005:0.05')
    add(e if larp else b,'LARP_MAP_MOUSE' if larp else 'MenuMouse','Map and menu mouse','default|1|0' if larp else '1|0')
    if larp:
        add(c,'wheel_invert','Invert scroll wheel','0|1')
        add(c,'vehicle_auto_center','Vehicle camera auto-center','1|auto|0')
        add(c,'keyboard_driving','Keyboard driving','0|1')
        add(c,'ads_sensitivity','Aim-down-sights multiplier',default='1',kind='float:0.1:2')
        add(c,'walk_scale','Walking speed',default='0.4',kind='float:0.1:0.95')
        add(c,'lmb_melee','Left-click melee','0|1')
        add(c,'stick_drag_range','Stick drag range',default='400',kind='int:50:5000')
    else: add(b,'SprintMode','Sprint mode','click|hold|tap|holda')
    group = 'Key bindings'
    keys = list(CLASSIC) if larp else ('MoveUp MoveDown MoveLeft MoveRight Sprint RT LT A B X Y LB RB LS RS Menu View DpadUp DpadDown DpadLeft DpadRight LookUp LookDown LookLeft LookRight').split()
    for key in keys:
        label = 'Jump / melee' if key=='jump' else key.replace('_',' ').capitalize() if larp else key
        add(c if larp else b,key,label,default='Built-in',kind='binding',
            hint=('Experimental flight binding. ' if key.startswith('flight_') else '')+'Enter key names separated by commas. Built-in restores the default.')
    if larp:
        group = 'Audio & haptics'
        add(e,'LARP_AUDIO_LOCK','Lock audio heap','default|0|1',hint='Locks up to 1 GiB of audio memory to prevent late-session crackle.')
        add(e,'LARP_DS_HAPTICS','DualSense USB haptics','default|1|0',hint='Default detects a USB DualSense. Requires title build 1.0.2.1.')
        add(e,'LARP_HAPTICS_GAIN_DB','Haptics gain (dB)',default='default',kind='float',hint='Runtime default is +8 dB. Enter a finite gain in decibels.')
    group = 'HUD & menus'
    add(m if larp else e,'perf_overlay' if larp else 'LARP_PERF_OVERLAY','Performance overlay','0|mini|1')
    if larp:
        add(p,'language','UI language','default|en|de|fr|pl|tr|zh-CN|zh-TW|es|pt-BR')
        add(m,'panel_corner','Overlay corner','top-left|top-right|bottom-left|bottom-right')
        add(m,'panel_scale','Overlay scale (%)','|'.join(map(str,range(50,151,10))),'100')
        add(m,'panel_opacity','Overlay opacity (%)','0|25|50|75|100','50')
        add(m,'panel_color','Overlay color','black|plum|graphite|navy|petrol|forest|wine|violet|brown|midnight')
        add(m,'panel_small_detail','Small overlay details','1|0')
        add(m,'advisor','Startup advisor','1|0')
        add(m,'style','F10 menu style','classic|new')
        add(m,'see','F10 transparency (%)','0|10|20|30|40|50|60|70|80','20')
        add(m,'text','F10 text size','small|medium|large|xlarge')
    group = 'Advanced'
    add('options','stream_budget','Streaming budget (MB)',default='default',kind='int:1:9999999')
    add('info','heap','NVIDIA shader heap',default='Driver managed',hint='Read-only here. Use the runtime configurator for the driver’s 1024 / 2048 MiB profiles.')
    add('launcher','skip_intro','Skip intro sequence','1|0')
    if not larp: add('options','licenses','Owned add-ons','all|none|ultimate|vcp',hint='Select the add-ons owned on your Xbox account.')
    if larp:
        add(m,'card_budget','Card VRAM budget (MB)','default|4096|6144|8192|10240|12288')
        add('layer','pipeline_cache_dir','Pipeline cache folder',default='default',kind='folder')
        add(e,'LARP_KEEP_DRAWN_PIPELINES','Keep recently drawn pipelines','default|1|0')
        add(e,'LARP_PIPELINE_WAIT_MS','Pipeline wait (ms)',default='default',kind='int:0:2147483647')
        add(e,'LARP_KEPT_MIPS_MB','Retained mip budget (MB)',default='default',kind='int:0:2147483647')
        add(e,'LARP_PRELOAD_THREADS','Preload threads','default|low|medium|high|max|'+'|'.join(map(str,range(1,33))))
        add(e,'LARP_SKIP_BINK','Skip Bink movies','default|0|1|all',hint='All also removes looping menu backgrounds.')
        add(e,'LARP_SKIP_INTRO','Skip intro movie','default|0|1')
        add(e,'LARP_SL_BUFFERS','Streamline back buffers','default|2|3|4|5|6|7|8')
        add(e,'LARP_NO_MODS','Disable native mods','default|1|0')
        add(e,'LARP_TRAINER','Trainer bridge','1|0')
        add(e,'LARP_HOST_NAME','Trainer host name',default='default',kind='name')
        group = 'Experimental'
        add(p,'hud_placement','Ultrawide HUD placement','default|centered|screen edges')
        add(p,'hud_scale','Ultrawide HUD scale','default|50%|75%|100%|125%|150%')
        add(p,'nvapi_cvv','NVAPI ReBAR fallback','default|off|on')
        add(p,'first_person','First-person view','default|off|on')
        add(m,'mfg_unlocker','MFG unlocker','0|1',hint='Can break DLSS on RTX 20/30 hardware. Requires the optional library.')
        add('layer','keep_graphics_pipelines','Keep all graphics pipelines','default|off|on',hint='64 GiB+ RAM only. May exhaust available memory.')
        add(c,'flight_mouse','Pilot-seat mouse controls','0|1')
        for var,label in [('KEEP_GAME_TAA','Keep title TAA with upscaling'),('FG_HUDLESS','HUD-less frame generation'),('FG_PACE_MADE','Frame generation pacing'),('REFLEX_SLEEP','Reflex sleep')]:
            add(e,'LARP_'+var,label,'default|0|1')
        add(e,'LARP_FSR_AUTO_EXPOSURE','FSR auto exposure','default|0')
        add(e,'LARP_FSR_PRE_EXPOSURE','FSR pre-exposure',default='default',kind='positive')
    add('info','untested','81 untested graphics keys',default='Read-only',hint='Experimental title settings are not verified on PC. Inspect them in the runtime’s F10 menu.')
    return tuple(rows)
