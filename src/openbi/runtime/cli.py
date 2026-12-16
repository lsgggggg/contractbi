"""Installed and developer paths share this single runtime CLI."""
import argparse
import json
from pathlib import Path
import sys
from openbi.config.settings import load_settings, read_json, SettingsError
from .errors import RuntimeFailure
from . import admin_cli
from .ipc_deadline import bounded_timeout, DEFAULT_TIMEOUT_SECONDS
from .lifecycle import start, stop, write_private
from .preflight import check_paths

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise RuntimeFailure('invalid_contract', 3)


ERROR_HINTS = {
    'unsafe_data_dir': 'Use an absolute, symlink-free data directory owned by the current user with mode 0700. '
                       'On macOS the volume must enforce ownership. In a container use the named data volume '
                       'and a read-only configuration. 请使用当前用户所有、权限为 0700、没有符号链接的目录。'
                       ' macOS 卷须启用所有权。',
    'config_conflict': 'Match --mode and --data-dir to the configuration file. Use separate data '
                       'directories for demo and up. For an older demo directory, omit --data-dir or choose a new private directory. 演示和正式启动请使用各自的私有数据目录。',
    'invalid_contract': 'Check the command options and provide a complete JSON runtime configuration.',
    'port_in_use': 'Choose an unused loopback port or stop the running instance first.',
    'not_ready': 'Start the service and wait for readiness before retrying.',
    'init_failed': 'Check server.log in the data directory for startup details.',
}

def main(argv=None):
    command_line = list(sys.argv[1:] if argv is None else argv)
    p = Parser(prog='contractbi', description='Run and administer a local governed BI workbench.')
    sub = p.add_subparsers(dest='command', required=True)
    commands = {
        'up': 'Start the local service.',
        'demo': 'Start the offline synthetic showcase.',
        'stop': 'Stop the service for a data directory.',
        'doctor': 'Check the installation and, when supplied, runtime paths.',
        'settings': 'Inspect effective public settings.',
    }
    for name, help_text in commands.items():
        q=sub.add_parser(name, help=help_text, description=help_text)
        q.add_argument('--data-dir', help='Absolute path to a private data directory.')
        q.add_argument('--json', action='store_true', help='Print a machine-readable result.')
        q.add_argument('--write-json')
        if name in ('up','doctor','settings'):
            q.add_argument('--config', required=name == 'up', help='Path to a complete runtime JSON file.')
            q.add_argument('--env-file');q.add_argument('--mode',choices=('offline','live'))
            q.add_argument('--port',type=int)
        if name=='up':
            q.add_argument('--detach',action='store_true');q.add_argument('--wait-ready',action='store_true')
        if name=='demo':
            q.add_argument('--port',type=int,help='Local HTTP port (default: 18080).')
            q.add_argument('--detach',action='store_true')
            q.add_argument('--no-browser',action='store_true')
        if name=='stop': q.add_argument('--wait',action='store_true')
    init = sub.add_parser('init-config', help='Write a validated local runtime configuration.')
    init.add_argument('--data-dir', required=True)
    init.add_argument('--output', required=True, help='New configuration file, mode 0600.')
    init.add_argument('--resource-root', action='append', default=[])
    init.add_argument('--mode', choices=('offline', 'live'), default='offline')
    init.add_argument('--port', type=int, default=18080)
    init.add_argument('--base-url', help='HTTPS OpenAI-compatible API base URL.')
    init.add_argument('--model', help='Provider model name.')
    init.add_argument('--secret-ref', help='Environment variable suffix (default: primary).')
    init.add_argument('--json', action='store_true')
    for noun,verbs in (('workspace',('create',)),('resource',('register',)),('session',('create',)),
                       ('data',('import',)),('catalog',('inspect','confirm','publish')),('policy',('publish',))):
        q=sub.add_parser(noun);actions=q.add_subparsers(dest='verb',required=True)
        for verb in verbs:
            r=actions.add_parser(verb);r.add_argument('--data-dir',required=True);r.add_argument('--input',required=True)
            r.add_argument('--json',action='store_true');r.add_argument('--write-json');r.add_argument('--workspace')
            r.add_argument('--session-file');r.add_argument('--credentials-out')
            r.add_argument('--timeout-seconds',type=float,default=DEFAULT_TIMEOUT_SECONDS)
    args=None
    try:
        args=p.parse_args(command_line)
        if args.command == 'init-config':
            from .config_init import initialize_config
            out = {'ok': True, 'data': initialize_config(args)}
        elif args.command=='stop':
            if not args.data_dir: raise RuntimeFailure('invalid_contract',3)
            out={'ok':True,'data':stop(args.data_dir).model_dump(mode='json')}
        elif args.command=='demo':
            from .demo import announce, demo_settings

            settings = demo_settings(args.data_dir, args.port)

            def launched(receipt):
                data = receipt.model_dump(mode='json', exclude={'bootstrap_file_ref'})
                output = {'ok': True, 'data': data}
                if args.write_json:
                    write_private(Path(args.write_json).absolute(), output)
                if args.json:
                    print(json.dumps(output), flush=True)
                announce(receipt, settings.data_dir, browser=not args.no_browser,
                         detach=args.detach, quiet=args.json)

            start(settings, detach=args.detach, demo_mode=True, on_ready=launched)
            return 0
        elif args.command in ('up','doctor','settings'):
            if args.command == 'doctor' and not any(
                (args.data_dir, args.config, args.env_file, args.mode, args.port)
            ):
                result = {'ok': True, 'data': {'checks': [
                    {'code': 'installation', 'status': 'pass'},
                    {'code': 'paths', 'status': 'not_configured'},
                ]}}
                if args.write_json:
                    write_private(Path(args.write_json), result)
                print(json.dumps(result))
                return 0
            if args.command == 'up':
                from .preflight import check_container_configuration
                check_container_configuration(args.config, args.env_file)
            overrides={k:getattr(args,k) for k in ('mode','data_dir','port') if getattr(args,k) is not None}
            settings=load_settings(data_dir=args.data_dir,config=args.config,env_file=args.env_file,
                                   cli=overrides,require_config=args.command=='up')
            if args.command=='settings': out={'ok':True,'data':settings.public_view()}
            elif args.command=='doctor':
                check_paths(settings)
                out={'ok':True,'data':{'mode':settings.mode,'checks':[{'code':'paths','status':'pass'}]}}
            else: out={'ok':True,'data':start(settings,detach=args.detach,wait_ready=args.wait_ready).model_dump(mode='json')}
        else:
            timeout=bounded_timeout(args.timeout_seconds)
            operation=args.command+'.'+args.verb
            if args.credentials_out and operation!='session.create': raise RuntimeFailure('invalid_contract',3)
            if operation=='session.create' and not args.credentials_out: raise RuntimeFailure('invalid_contract',3)
            session=None
            if args.session_file:
                file=Path(args.session_file)
                from .preflight import permission_evidence
                permission_evidence(file.parent)
                if file.is_symlink() or file.stat().st_mode & 0o077: raise RuntimeFailure('unsafe_data_dir',2)
                session=read_json(file).get('session_id')
            out=admin_cli.call(operation,read_json(args.input),data_dir=args.data_dir,
                               workspace=args.workspace,session_id=session,timeout=timeout)
            if out['ok'] and operation=='session.create':
                ref=out['data']['session_file_ref']
                admin_cli.credentials_output(Path(args.data_dir)/'secrets'/(ref+'.json'),args.credentials_out)
        if getattr(args, 'write_json', None): write_private(Path(args.write_json),out)
        print(json.dumps(out))
        return 0 if out['ok'] else 1
    except SettingsError as error:
        failure=RuntimeFailure(error.code,3)
    except RuntimeFailure as error: failure=error
    except (OSError,ValueError,KeyError,TypeError): failure=RuntimeFailure('init_failed')
    if args is not None and getattr(args,'write_json',None):
        try:
            destination = Path(args.write_json)
            write_private(destination.absolute() if args.command == 'demo' else destination, failure.envelope())
        except Exception: pass
    if '--json' in command_line:
        print(json.dumps(failure.envelope()))
    else:
        advice = ERROR_HINTS.get(failure.code, 'See contractbi --help for command usage.')
        # Do not echo arbitrary argument values or configuration contents.
        print(f'contractbi: {failure.code}. {advice}', file=sys.stderr)
    return failure.exit_code

if __name__=='__main__': sys.exit(main())
