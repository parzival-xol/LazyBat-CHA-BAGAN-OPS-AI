"""Separate action worker; shared transactions make simulated effects restart safe."""
import argparse
import os
from threading import Event
from application import Application


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',default=os.getenv('OPS_DATABASE','platform.sqlite3'))
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    app=Application(args.db)
    stop=Event()
    try:
        while True:
            with app.health.span('worker_dispatch'):
                worked=app.work_once()
            app.health.flush()
            if args.once:break
            if not worked:stop.wait(1)
    except KeyboardInterrupt:stop.set()


if __name__=='__main__':main()
