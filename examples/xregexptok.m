% regexp 'tokens' with 'once': the groups of the first match (groups that take no part are left out; none without groups or a match); named groups (?<name>...)
t = regexp('key=val', '(\w+)=(\w+)', 'tokens', 'once');
fprintf('%d [%s] [%s]\n', numel(t), t{1}, t{2});
t = regexp('a1b22', '[a-z](\d+)', 'tokens', 'once'); fprintf('%d %s\n', numel(t), t{1});
t = regexp('abc', '(z)', 'tokens', 'once'); disp(isempty(t))
t = regexp('ab', 'b', 'tokens', 'once'); disp(numel(t))
t = regexp('x=1', '(?<name>\w)=(?<v>\d)', 'tokens', 'once'); fprintf('%s %s\n', t{:});
[m, t] = regexp('size 12x34', '(\d+)x(\d+)', 'match', 'tokens', 'once');
fprintf('%s: %s by %s\n', m, t{1}, t{2});
w = str2double(t{1}) * str2double(t{2}); disp(w)
t = regexp('Hello World', '(h)(e)', 'tokens', 'once', 'ignorecase'); fprintf('%s', t{:}); fprintf('\n');
