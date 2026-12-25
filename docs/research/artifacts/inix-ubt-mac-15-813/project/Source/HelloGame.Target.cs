using UnrealBuildTool;
using System.Collections.Generic;
public class HelloGameTarget : TargetRules
{
	public HelloGameTarget(TargetInfo Target) : base(Target)
	{
		Type = TargetType.Game;
		DefaultBuildSettings = BuildSettingsVersion.Latest;
		IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
		ExtraModuleNames.Add("HelloGame");
	}
}
