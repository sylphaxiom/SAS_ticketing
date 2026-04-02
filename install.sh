#!/bin/bash

# Exit immediately if a command exits with a non-zero status
set -e

INSTALL_DIR="/opt/sas/servicenow"

# If the current directory is not the install directory, copy stuff and things.
if ! [[ "./" -ef "$INSTALL_DIR" ]]; then
    echo "Current directory is not $INSTALL_DIR, copying files..."
    cp ./conf.json $INSTALL_DIR/conf.json
    cp ./requirements.txt $INSTALL_DIR/requirements.txt
    cp ./SAS_ticketing.py $INSTALL_DIR/SAS_ticketing.py
fi

PYTHON_SCRIPT="$INSTALL_DIR/SAS_ticketing.py"
VENV_DIR="$INSTALL_DIR/sasvenv"
REQUIREMENTS_FILE="$INSTALL_DIR/requirements.txt"

# 0. Check Python version and ensure minimum of 3.14
PYTHON_VERSION=$(python3 --version 2>&1 | awk '{print $2}')
if [[ "$PYTHON_VERSION" =~ ^3\.12 ]]; then
    echo "Python version is 3.12, proceeding..."
else
    echo "Python version is not 3.12, please install Python 3.12 or higher, exiting..."
    exit(1)

# 1. Create a Python virtual environment if it doesn't exist
if [ ! -d "$VENV_DIR" ]; then
    echo "Creating Python virtual environment..."
    python3 -m venv "$VENV_DIR"
fi

# 2. Activate the virtual environment
source "$VENV_DIR/bin/activate"

# 3. Install dependencies
if [ -f "$REQUIREMENTS_FILE" ]; then
    echo "Installing Python dependencies and updating pip..."
    pip install -U pip
    pip install -r "$REQUIREMENTS_FILE"
else
    echo "No requirements.txt found. Proceeding without installing dependencies."
fi