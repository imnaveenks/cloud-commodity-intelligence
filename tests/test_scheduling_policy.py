"""Independent calendar model for normal cadence versus the heartbeat window."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import unittest
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]


class SchedulingPolicyTests(unittest.TestCase):
    def setUp(self):
        resources=json.loads((ROOT/'infrastructure/platform.template.json').read_text())['Resources']
        schedule=resources['Schedule']['Properties'];heartbeat=resources['MissingSuccess']['Properties']
        fields=schedule['ScheduleExpression'][5:-1].split()
        names={'MON':0,'TUE':1,'WED':2,'THU':3,'FRI':4,'SAT':5,'SUN':6}
        self.days={names[name] for name in fields[4].split(',')};self.hour=int(fields[1]);self.minute=int(fields[0])
        self.zone=ZoneInfo(schedule['ScheduleExpressionTimezone'])
        self.period=timedelta(seconds=heartbeat['Period']);self.n=heartbeat['EvaluationPeriods']
        self.assertEqual(heartbeat['DatapointsToAlarm'],self.n)

    def nominal_alarm(self, successes, now):
        end=now.replace(minute=0,second=0,microsecond=0)
        # CloudWatch is allowed to retrieve additional data; this models the
        # configured five periods, not a substitute for a real five-day outage.
        return all(not any(end-self.period*(i+1)<=event<end-self.period*i for event in successes) for i in range(self.n))

    def test_healthy_month_has_no_gap_based_false_alert(self):
        start=datetime(2026,11,1,tzinfo=self.zone);successes=[]
        for day in range(70):
            due=(start+timedelta(days=day)).replace(hour=self.hour,minute=self.minute)
            if due.weekday() in self.days:successes.append((due+timedelta(seconds=80)).astimezone(timezone.utc))
        begin=datetime(2026,12,1,tzinfo=timezone.utc)
        for hour in range(31*24):
            now=begin+timedelta(hours=hour)
            self.assertFalse(self.nominal_alarm([t for t in successes if t<=now],now),now.isoformat())

    def test_missing_all_runs_eventually_breaches(self):
        success=datetime(2026,12,3,0,1,tzinfo=timezone.utc)
        self.assertFalse(self.nominal_alarm([success],success+timedelta(days=4)))
        self.assertTrue(self.nominal_alarm([success],success+timedelta(days=6)))


if __name__=='__main__':unittest.main()
