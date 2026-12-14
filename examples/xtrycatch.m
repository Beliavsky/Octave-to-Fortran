% try/catch: an error() raised directly in the try block runs the catch block
try
  error('demo:bad', 'value %d is bad', 3);
catch err
  disp(err.message)
  disp(err.identifier)
end
for k = 1:3
  try
    if k == 2
      error('bad k = %d', k);
    end
    fprintf('ok %d\n', k);
  catch e
    fprintf('caught: %s\n', e.message);
  end
end
try
  x = 1;
catch
  disp('never')
end
disp(x)
