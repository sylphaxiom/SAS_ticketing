#!"/opt/sas/servicenow/sasvenv/Scripts/python.exe"
import os
import datetime
import shutil
import logging
import requests
import json
import threading
import re
import time
import urllib.parse as pURL
from dotenv import load_dotenv
load_dotenv()
log = logging.getLogger(__name__)
today = datetime.date.today()
stamp = datetime.datetime.now().replace(microsecond=0)
PWD = os.environ['PWD_S']
curDir = os.path.dirname(os.path.abspath(__file__))

def init_setup():

    # Hoist CallerID and Stop_File to global
    global APPID
    global STOP
    global BASE

    # Set up logging and archive if necessary
    month = today.month
    year = today.year
    oldMonth = month - 1
    oldYear = year
    if oldMonth == 0:
        oldMonth = 12
        oldYear = year - 1

    logStamp = f'{month}_{year}'
    oldStamp = f'{oldMonth}_{oldYear}'
    logDir = os.path.join(curDir, 'Logs')
    arcDir = os.path.join(curDir, 'Archive')

    if not os.path.exists(logDir):
        os.mkdir(logDir)
    if not os.path.exists(arcDir):
        os.mkdir(arcDir)

    logPath = os.path.join(logDir, f'{logStamp}_SAS_ticketing.log')
    oldLogPath = os.path.join(logDir, f'{oldStamp}_SAS_ticketing.log')
    arcLogPath = os.path.join(arcDir, f'{oldStamp}_SAS_ticketing.log')
    logging.basicConfig(filename=logPath, level=logging.INFO)

    log.info(f'-------------------- {stamp} --------------------')
    log.info(f'Logging initialized, checking for logs to archive...')

    if os.path.exists(oldLogPath):
        log.info(f'Located old log file {oldLogPath}, moving to archive...')
        try:
            shutil.move(oldLogPath, arcLogPath)
        except Exception as e:
            log.warning(f'An error occurred while trying to archive the log files...')
            log.warning(f'Error details: {e}')

    log.info(f'Loading config and building data object...')

    # Load config and build errFiles list

    cfgPath = os.path.join(curDir, 'conf.json')
    try:
        with open(cfgPath) as cfg_in:
            config = json.load(cfg_in)
    except FileNotFoundError as e:
        log.error(f'Unable to locate {cfgPath}! This is required for operation, please ensure valid conf.json file is present in the script\'s directory')
        log.error(f'I cannot proceed without the config file. Exiting script...')
        raise
    except Exception as e:
        log.warning(f'An unknown error has occurred while loading JSON data from {cfgPath}')
        log.warning(f'Exception: {e}')
        log.warning(f'Config: {json.dump(config)}')

    keys = list(config.keys())
    errFiles = []
    cfgKeys = ['Files','CI','CallerID','Impact','Urgency','Stop_File','Base_Url']
    if not keys == cfgKeys:
        log.error(f'It looks like the config file keys don\'t match the expected list.')
        log.error(f'Please ensure the config file consists of the following keys:\n{cfgKeys}')
        log.debug(f'Expected: {cfgKeys}')
        log.debug(f'Actual  : {keys}')
        raise

    for fileName,values in config['Files'].items():
        name = fileName
        ciVal = values['ci'] if 'ci' in values.keys() else config['CI']
        assignee = values['assignee'] if 'assignee' in values.keys() else ''
        agVal = values['assignGroup'] if 'assignGroup' in values.keys() else ''
        imp = values['impact'] if 'impact' in values.keys() else config['Impact']
        urg = values['urgency'] if 'urgency' in values.keys() else config['Urgency']

        errFile = {
            "name": name,
            "ci": ciVal,
            "ag": agVal,
            "assignee": assignee,
            "impact": imp,
            "urgency": urg,
            "shortDesc": '',
            "description": '',
            "present": False
        }
        errFiles.append(errFile)
        log.debug(f'Only values that can be empty in errFiles: assignee, agVal, shortDesc, and description...\nerrFile: {errFile}')

    APPID = config['CallerID']
    Stop_File = config['Stop_File']
    BASE = config['Base_Url']
    STOP = os.path.join(curDir,Stop_File)

    log.info(f'Script initialized. Proceeding to check files...')
    return errFiles

def check_files(errFiles):
    log.debug(f'Entering check_files() function to check for presence of error files and stop file...')
    proceed = False
    # fcounter = 0

    # Check for the presence of the Stop file
    log.debug(f'Checking for presence of stop file {STOP}...')
    if os.path.exists(STOP):
        log.info(f'Stop file has been located in the current directory. Exiting script...')
        return proceed
    else:
        log.info(f'No stop file found in current directory. Proceeding to check for error files...')

    # Stop file is not there so check and process the file list
    # filelist = []
    # cilist = []
    for file in errFiles:
        # filelist.append(file['name'])
        fpath = os.path.join(curDir, file['name'])
        if os.path.exists(fpath):
            log.info(f'Error file {file['name']} located, marking as present for processing...')
            file['present'] = True
            proceed = True
            # fcounter += 1
            # if file['ci'] not in cilist:
            #     cilist.append(file['ci'])

    # Set proceed based on count of valid files and return
    if proceed:
        with open(STOP, 'x'): pass
        log.info(f'There were error files located. Stop file placed and proceeding to ticket value validation...')
    else:
        log.info(f'No error files were found. Exiting script...')

    return proceed

def thread_values(errFiles):
    log.debug(f'Entering thread_values() function to query ServiceNow for the CI, Assignment Group, and AppID then add it to errFiles...')

    othreads = []
    c = threading.Thread(target=validate_ci, kwargs={"errFiles":errFiles})
    a = threading.Thread(target=validate_appid)
    for err in errFiles:
        if 'assignee' in err.keys():
            appid = err['assignee']
            u = threading.Thread(target=validate_appid, kwargs={"appid":appid})
            othreads.append(u)
        if err['ag'] != '':
            g = threading.Thread(target=validate_ag, kwargs={"errFiles":errFiles})
            othreads.append(g)

    c.start()
    a.start()

    c.join()
    a.join()

    log.info(f'CIs, Assignment Groups, and AppID have all been validated. Proceeding to parse files...')

def thread_files(errFiles):
    log.debug(f'Entering thread_files() function to split tasks into thread to process data...')
    log.debug(f'Initial errFiles object is:\n{errFiles}')

    # Count present files and branch based on that
    incidents = []
    errCount = 0
    for err in errFiles:
        if err['present']:
            errCount += 1

    if errCount == 4:
        log.info(f'All 4 files are present, creating a single ticket with all info available...')
        fThreads = []
        shortDesc = f'Hourly Connectivity Test Failure - All Data Sources'
        for error in errFiles:
            log.debug(f'Original error object is:\n{error}')
            f = threading.Thread(target=parse_file, kwargs={"ferror": error}, name=error['name'])
            fThreads.append(f)
        for f in fThreads:
            f.start()
        for f in fThreads:
            f.join()

        log.debug(f'Final errFiles object is:\n{errFiles}')

        # Create 1 incident for all tickets
        # NOTE If you have more than 1 CI, it will make the same ticket for all CIs
        cilist = []
        cinames = []
        fileList = [e['name'] for e in errFiles]
        description = ''
        # Add the description to the main description then add CI if unique
        for err in errFiles:
            description += f'{err['description']}\n'
            if err['ci'] not in cinames:
                cinames.append(err['ci'])
                cilist.append({'ci':err['ci'],'ag':err['ag'],'assignee':err['assignee'],'impact':err['impact'],'urgency':err['urgency']})
        # Loop through cilist to create ticket for each CI
        for cis in cilist:
            ferror = {
                'name':'All_Data_Sources',
                'ci':cis['ci'],
                'ag':cis['ag'],
                'assignee':cis['assignee'],
                'impact':cis['impact'],
                'urgency':cis['urgency'],
                'shortDesc':shortDesc,
                'description':description,
                'fileList': fileList
            }
            incidents.append(create_incident(ferror))
        log.info(f'Incident creation calls have been made and files are attached. Wrapping things up...')
    else:
        log.info(f'Only {errCount} files found, creating individual tickets for each file...')
        fThreads = []
        cThreads = []
        for error in errFiles:
            if error['present']:
                failure = error['name'].split('.')[0]
                error['shortDesc'] = f'SAS {failure}'
                f = threading.Thread(target=parse_file, kwargs={"ferror": error}, name=error['name'])
                c = threading.Thread(target=create_incident, kwargs={"ferror": error}, name=error['name'])
                fThreads.append(f)
                cThreads.append(c)
        # Start and join the file processing threads
        for f in fThreads:
            f.start()
        for f in fThreads:
            f.join()
        log.info(f'Files have been processed. Proceeding to incident creation calls...')
        for c in cThreads:
            c.start()
        for c in cThreads:
            c.join()
        log.info(f'Incident creation calls have been made and files are attached. Wrapping things up...')

def parse_file(ferror):
    log.debug(f'Entering parse_files() function as thread {threading.current_thread().name} to parse {ferror['name']}')

    # Load contents of file and add it to the description
    description = f'Errors processed for {threading.current_thread().name} - \n'
    with open(os.path.join(curDir,ferror['name']), 'r') as e:
        lines = e.readlines()
    for line in lines:
        # Eliminate the fat from the beginning and end
        meat = re.sub(r'^line=\d*\s*ERROR:', 'ERROR:', line)
        trmdMeat = re.sub(r'\ssystem=\w*\s$', '', meat)
        # Split the trimmed meat up by ':' to get the steps of the error
        potatoes = trmdMeat.split(':')
        stackCount = 0
        stack = ''
        for potato in potatoes:
            lead = '\t' * stackCount + '- '
            stack += lead + potato + '\n'
            stackCount += 1
        description += stack
    ferror['description'] = description
    log.info(f'{threading.current_thread().name} has successfully been processed. Proceeding with ticket creation...')
    
def create_incident(ferror):
    log.debug(f'Entering create_incident() function as thread {threading.current_thread().name} to create incident for {ferror['name']}')

    # Pull abend variables
    sender = APPIDsid
    cmdb_ci = ferror['ci']
    group_name = ferror['ag']
    assignee = ferror['assignee']
    impact = ferror['impact']
    urgency = ferror['urgency']
    short_desc = ferror['shortDesc']
    description = ferror['description']
    
    URL = f"{BASE}table/incident?sysparm_fields=sys_id%2Cnumber"
    headers={
        "Content-Type":"application/json",
        "Accept":"application/json"
    }
    body = {
        "assignment_group":group_name,
        "assigned_to":assignee,
        "cmdb_ci":cmdb_ci,
        "u_affected_user":sender,
        "caller_id":sender,
        "impact":impact,
        "description":description,
        "short_description":short_desc,
        "caller":sender,
        "urgency":urgency,
        "parent":""
    }

    req = requests.post(URL,json=body,auth=(APPID,PWD), headers=headers)
    threads = []

    # Check for 201 or WARNING
    if (req.status_code == 201):
        try:
            # Try to parse JSON
            response = req.json()
        except requests.exceptions.JSONDecodeError:
            # Input is unexpected format, Raise exception
            log.error(f"A JSON error occurred! Response text: {req.text}")
        # Add response for logging
        incSid = response['result']['sys_id']
        incNum = response['result']['number']
        log.info(f'INC: {incNum} was created with sys_id of {incSid}')
        
        if 'fileList' in ferror:
            fl = ferror['fileList']
            for f in fl:
                incFile = os.path.join(curDir,f)
                incident = (incFile, incNum, incSid)
                t = threading.Thread(target=update_incident, name=f'{incFile}_upd', kwargs={'incident': incident})
                threads.append(t)
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        else:
            incFile = os.path.join(curDir, ferror['name'])
            incident = (incFile, incNum, incSid)
            update_incident(incident=incident)

    else:
        # Using Warning since it could be another 201 error or 300 error
        log.warning(f'Something went wrong, the response code was something other than 201')
        log.warning(f'Response code: {req.status_code}')
        log.warning(f'Response text: {req.text}')

def validate_ci(errFiles):
    log.debug(f'Entering validate_ci() function to validate the CIs being used in the INCs...')

    # Query SNOW for all potential CIs and then add them to errFiles by updating ci and ag
    cilist = []
    for file in errFiles:
        if file['ci'] not in cilist:
            cilist.append(file['ci'])
        
    for ci in cilist:
        # Query parameters on cmdb_ci_appl table:
        #   install_status not = 7
        #   name = ci
        ciSafe = pURL.quote(ci)
        URL = f"{BASE}table/cmdb_ci_appl?sysparm_query=install_status!=7^name={ciSafe}"
        headers={
            "Content-Type":"application/json",
            "Accept":"application/json"
        }

        req = requests.get(URL,auth=(APPID,PWD), headers=headers)
        # Check for 200 or WARNING
        if (req.status_code == 200):
            try:
                # Try to parse JSON
                response = req.json()
            except requests.exceptions.JSONDecodeError:
                # Input is unexpected format, Raise exception
                log.error(f"An error occurred! Response text: {req.text}")
                raise
            if (len(response['result']) != 1):
                # THERE CAN BE ONLY ONE!
                log.warning(f'There should only be 1 value returned by the query. Proceeding with the first result...')
                for result in response['result']:
                    ci_name = result['name']
                    ci_ag = result['assignment_group']['value']
                    log.debug(f'Important values are as follows: Name: {ci_name} Assignment Group: {ci_ag}')
            # Assign the sys_id
            try:
                cisid = response['result'][0]['sys_id']
                agsid = response['result'][0]['assignment_group']['value']
            except IndexError as e:
                log.error(f'Looks like there were no results returned for the CI or Assignment Group.')
                log.error(f'Please check that the value in the config file is the exact name of the CI you intend to use.')
                raise
        else:
            # Using Warning since it could be another 200 error or 300 error
            log.warning(f'Something went wrong, the response code was something other than 200')
            log.warning(f'Response code: {req.status_code}')
            log.warning(f'Response text: {req.text}')
        if cisid:
            # If the cisid was found, return it.
            log.info(f'CMDB CI {ci} ({cisid}) has been located and validated')
        else:
            # Caller Id wasn't returned, Raise exception
            log.error(f'Something went wrong; the CI wasn\'t found!')
            log.error(f'Resposne is: {response}')
            log.error(f'Unable to proceed without CI. Exiting script...')
            raise
        if agsid:
            # If the agsid was found, return it.
            log.info(f'Assignment Group {agsid} has been located with CI')
        else:
            # Assignment Group wasn't returned, Raise exception
            log.error(f'Something went wrong; the Assignment Group wasn\'t found!')
            log.error(f'Resposne is: {response}')
            log.error(f'Unable to proceed without Assignment Group. Exiting script...')
            raise
        for err in errFiles:
            if err['ci'] == ci:
                err['ci'] = cisid
                # Only asssign ag if it is empty
                if not err['ag']:
                    err['ag'] = agsid

def validate_appid(appid=None):
    log.debug(f'Entering validate_appid() function to validate the appID being used to make calls...')

    global APPIDsid

    if not appid:
        appid = APPID

    # Query SNOW for appID to verify it is still present and active
    # Query parameters on sys_user table:
    #   user_name = APPID
    #   active = true
    URL = f"{BASE}table/sys_user?sysparm_query=user_name={appid}^active=true"
    headers={
        "Content-Type":"application/json",
        "Accept":"application/json"
    }

    req = requests.get(URL,auth=(APPID,PWD), headers=headers)
    # Check for 200 or WARNING
    if (req.status_code == 200):
        try:
            # Try to parse JSON
            response = req.json()
        except requests.exceptions.JSONDecodeError:
            # Input is unexpected format, Raise exception
            log.error(f"An error occurred! Response text: {req.text}")
            raise
        if (len(response['result']) != 1):
            # THERE CAN BE ONLY ONE!
            log.warning(f'There should only be 1 value returned by the query. Proceeding with the first result...')
        # Assign the sys_id
        APPIDsid = response['result'][0]['sys_id']
    else:
        # Using Warning since it could be another 200 error or 300 error
        log.warning(f'Something went wrong, the response code was something other than 200')
        log.warning(f'Response code: {req.status_code}')
        log.warning(f'Response text: {req.text}')
    if APPIDsid:
        # If the APPIDsid was found, return it.
        log.info(f'AppID {APPID} ({APPIDsid}) has been located and validated')
    else:
        # Caller Id wasn't returned, Raise exception
        log.error(f'Something went wrong; the AppID wasn\'t found!')
        log.error(f'Resposne is: {response}')
        log.error(f'Unable to proceed without AppID. Exiting script...')
        raise

def validate_ag(errFiles):
    log.debug(f'Entering validate_ag() function to validate the assignment group being used in the INCs...')

    # Query SNOW for all potential assignment groups and then add them to errFiles by updating ag
    # aglist = []
    # for file in errFiles:
    #     if 'assignGroup' not in file.keys():
    #         continue
    #     if file['assignGroup'] not in aglist:
    #         aglist.append({file['ci']: file['assignGroup']})
        
    for err in errFiles:
        # ag will be empty if no assignment group was provided.
        if err['ag'] == '':
            continue
        # Query parameters on cmdb_ci_appl table:
        #   install_status not = 7
        #   name = ci
        agSafe = pURL.quote(err['ag'])
        URL = f"{BASE}table/cmdb_ci_appl?sysparm_query=install_status!=7^name={agSafe}"
        headers={
            "Content-Type":"application/json",
            "Accept":"application/json"
        }

        req = requests.get(URL,auth=(APPID,PWD), headers=headers)
        # Check for 200 or WARNING
        if (req.status_code == 200):
            try:
                # Try to parse JSON
                response = req.json()
            except requests.exceptions.JSONDecodeError:
                # Input is unexpected format, Raise exception
                log.error(f"An error occurred! Response text: {req.text}")
                raise
            if (len(response['result']) != 1):
                # THERE CAN BE ONLY ONE!
                log.warning(f'There should only be 1 value returned by the query. Proceeding with the first result...')
                for result in response['result']:
                    ag_name = result['name']
                    log.debug(f'Important values are as follows: Name: {ag_name}')
            # Assign the sys_id
            try:
                agsid = response['result'][0]['sys_id']
            except IndexError as e:
                log.error(f'Looks like there were no results returned for the CI or Assignment Group.')
                log.error(f'Please check that the value in the config file is the exact name of the CI you intend to use.')
                raise
        else:
            # Using Warning since it could be another 200 error or 300 error
            log.warning(f'Something went wrong, the response code was something other than 200')
            log.warning(f'Response code: {req.status_code}')
            log.warning(f'Response text: {req.text}')
        if agsid:
            # If the agsid was found, return it.
            log.info(f'Assignment Group {agsid} has been located and validated.')
            err['ag'] = agsid
        else:
            # Assignment Group wasn't returned, Raise exception
            log.error(f'Something went wrong; the Assignment Group wasn\'t found!')
            log.error(f'Resposne is: {response}')
            log.error(f'Unable to proceed without Assignment Group. Exiting script...')
            raise

def update_incident(incident):
    # Pull abend variables
    incId = incident[2]
    incNo = incident[1]
    output = incident[0]
    fileName = os.path.basename(output)
    
    URL = f"{BASE}attachment/file?table_name=incident&table_sys_id={incId}&file_name={fileName}"
    headers={
        "Content-Type":"text/plain",
        "Accept":"application/json"
    }

    req = requests.post(URL,data=output, auth=(APPID,PWD), headers=headers)

    # Check for 201 or WARNING
    if (req.status_code == 201):
        try:
            # Try to parse JSON
            response = req.json()
        except requests.exceptions.JSONDecodeError:
            # Input is unexpected format, Raise exception
            log.error(f"An error occurred! Response text: {req.text}")
            return False
        # Add response for logging
        dLink = response['result']['download_link']
        log.info(f'{fileName} successfully addded to {incNo} with link: {dLink}')
        return True
    else:
        # Using Warning since it could be another 201 error or 300 error
        log.warning(f'Something went wrong, the response code was something other than 201')
        log.warning(f'Response code: {req.status_code}')
        log.warning(f'Response text: {req.text}')
        return False

if __name__ == "__main__":
    start = time.monotonic()
    # Main app flow
    errFiles = init_setup()
    if check_files(errFiles):
        thread_values(errFiles)
        thread_files(errFiles)
    end = time.monotonic()
    log.info(f'Script completed in {end - start} seconds.')