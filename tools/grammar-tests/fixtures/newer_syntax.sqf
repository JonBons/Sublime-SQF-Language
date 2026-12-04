// Newer SQF (2.20+): hashmaps, JSON, regex, array helpers,
// pylons, optics, vehicle sensors and newer operators.
private _map = createHashMapFromArray [["key", 1], ["other", 2]];
private _value = _map getOrDefault ["key", 0];
private _computed = _map getOrDefaultCall ["key", { 42 }];
private _json = toJSON _map;
private _fromJson = fromJSON _json;
private _gameValue = jsonToGameValue _json;
private _jsonAgain = gameValueToJSON _gameValue;
private _keys = keys _map;
private _values = values _map;

private _matches = "abc123" regexMatch "[0-9]+";
private _found = "abc123" regexFind "[0-9]+";
private _replaced = "abc123" regexReplace ["[0-9]+", "456"];
private _parts = "a,b,c" splitString ",";
private _joined = _parts joinString "-";

private _doubled = [1, 2, 3] apply { _x * 2 };
private _filtered = [1, 2, 3] select { _x > 1 };
private _index = [0, 1, 2] findIf { _x == 2 };
private _sum = 1 + 2;
[["_unit", objNull], ["_index", 0]] params ["_unit", "_index"];

private _pylons = getPylonMagazines vehicle player;
vehicle player setPylonLoadout [0, "PylonRack_1Rnd_Missile_AA_04_F"];
vehicle player setPylonsPriority [1, 2];
private _optics = getOpticsMode player;
player setOpticsMode 1;
private _pilotOptics = getPilotCameraOpticsMode vehicle player;
vehicle player setPilotCameraOpticsMode 1;
private _turretOptics = getTurretOpticsMode [vehicle player, [0]];
[vehicle player, [0]] setTurretOpticsMode 1;

private _reports = vehicle player vehicleReportRemoteTargets;
vehicle player setVehicleReportRemoteTargets true;
private _receives = vehicle player vehicleReceiveRemoteTargets;
vehicle player setVehicleReceiveRemoteTargets true;
private _reportsOwn = vehicle player vehicleReportOwnPosition;
vehicle player setVehicleReportOwnPosition true;
private _radar = isVehicleRadarOn vehicle player;
vehicle player setVehicleRadar 1;

private _freefall = getUnitFreefallInfo player;
private _moves = getUnitMovesInfo player;
private _entity = getEntityInfo player;
private _fov = getObjectFOV vehicle player;
vehicle player setObjectScale 1.2;

private _dlcs = getDLCs 1;
private _asset = getAssetDLCInfo ["", "x"];

private _selected = [1, 2, 3] # 0;
private _config = configFile >> "CfgVehicles" >> "CAManBase";
switch (_optics) do {
    case 0: { hint "normal"; };
    case 1: { hint "thermal"; };
    default { hint "other"; };
};

try {
    throw "test";
} catch {
    hint str _exception;
};

// Newer collection, matrix and DLC helpers
private _defaults = [["_a", 1], ["_b", 2, [0]]] params ["_a", "_b"];
private _reverse = [1, 2, 3] forEachReversed { systemChat str _x; };
{ systemChat str _x; } forEachMember (units player);
{ systemChat str _x; } forEachMemberAgent (units player);
{ systemChat str _x; } forEachMemberTeam [player];
private _inArea = [0, 0, 0] inAreaArray [0, 0, 0, 10, 10, 0, true];
private _indices = [0, 0, 0] inAreaArrayIndexes [0, 0, 0, 10, 10, 0, true];
private _vector = [1, 2, 3] vectorLinearConversion [0, 0, 0, 1, 1, 1, true, false];
private _matrix = [[1, 0], [0, 1]] matrixMultiply [[1, 0], [0, 1]];
private _transpose = [[1, 0], [0, 1]] matrixTranspose;
private _exec = [player] remoteExecCall ["TAG_fnc_test", 0];
private _loadout = getUnitLoadout player;
player setUnitLoadout _loadout;
private _zeroing = currentZeroing player;
player setWeaponZeroing ["arifle", 100];
private _aim = getCustomAimCoef player;
player setCustomAimCoef 0.5;
private _viewDir = getCameraViewDirection player;
private _hashObject = createHashMapObject [[["key", 1]]];
player setObjectArguments [0, 0, 0];
private _personDLCs = getPersonUsedDLCs player;
private _missionDLCs = getMissionDLCs;
private _dlcAvailable = isDLCAvailable "test";
private _mods = getLoadedModsInfo;
private _sites = allSites;
player action ["SitDown", player];