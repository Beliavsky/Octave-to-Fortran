% weekday: day numbers of scalars and arrays; [n, s] = weekday(d) and the 'long' names
d = datenum(2024, 2, 29);
disp(weekday(d))
[n, s] = weekday(d); disp(n); disp(s)
[n, s] = weekday(d + 0.75, 'long'); disp(n); disp(s)
disp(weekday(d + (0:7)))
[~, s] = weekday(730000); disp(s)
for y = 2020:2023
  w = weekday(datenum(y, 1, 13));
  if w == 6, fprintf('%d: Friday 13 January\n', y); end
end
