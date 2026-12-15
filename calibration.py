"""Thin CLI alias. All gates and processing remain in the frozen runner."""
import sys
from src.simulation.formal_experiment import main

if __name__ == '__main__':
    sys.argv.insert(1, 'calibrate')
    main()
